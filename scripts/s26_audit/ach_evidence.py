# ruff: noqa: E501
"""S26-ACH-EVIDENCE: ACH 系の教師の入力の根拠が「情勢の問い・claim と同じ事案か / 問いに関係するか」を全数で点検し、直す。

    .venv/bin/python -m scripts.s26_audit.ach_evidence units     # 行 → 判定の単位 (本文は書かない)
    .venv/bin/python -m scripts.s26_audit.ach_evidence judge     # 盲検の Opus (教師の出力は見せない)
    .venv/bin/python -m scripts.s26_audit.ach_evidence rows      # 行ごとの無関係な根拠 → rows.json と率
    .venv/bin/python -m scripts.s26_audit.ach_evidence cap-audit # 型 D の未監査行の内容監査 (OTHER_RUBRIC + 確認)
    .venv/bin/python -m scripts.s26_audit.ach_evidence regen     # 無関係な根拠を外して再生成 (1 回直し)
    .venv/bin/python -m scripts.s26_audit.ach_evidence write     # 新しいファイル + manifest

出力は data/eval/s26_ach_evidence_check/。本文・教師の出力は出力ファイルに書かない (id・sha・判定・短い理由だけ)。
Opus は claude-code-bridge (adjudication_cache 経由)、裁定のロック (取れなければ待つ)、台帳 adjudication_ledger.jsonl に段ごとに追記。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from scripts.s26_audit import common as c
from scripts.s26_audit.run import Budget, StopError, call

ITEM = "S26-ACH-EVIDENCE"
OUT = c.ROOT / "data" / "eval" / "s26_ach_evidence_check"
TD = c.ROOT / "data" / "mlx" / "teacher"
OPUS_CAP = 800
JUDGE_RUBRIC_ID = "s26-ach-evidence-relevance-v1"
CHUNK = 8
BODY_CHARS = 1000
LOCK_WAIT_SECONDS = 0.3
CALLS_PER_LOCK = 25

FILES = {
    "ach_s24b": "ach_s24b.jsonl",  # 組み直しで実際に使われる版 (build_dataset_s25 の S24_ACH_TEACHER 既定)
    "ach_s24_orig_excerpt": "ach_s24_orig_excerpt.jsonl",
    "ach_standing_s24b": "ach_standing_s24b.jsonl",
    "ach_standing_s25_fin": "ach_standing_s25_fin.jsonl",
    "ach_capability_s26": "ach_capability_s26.jsonl",
    "ach_aux_s24b": "ach_aux_s24b.jsonl",
    "claim_rewrite_standing_s26": "claim_rewrite_standing_s26.jsonl",
}
SRC = re.compile(r"^--- \[(\d+)\] (.*?) ---\n(.*?)(?=^--- \[\d+\] |\Z)", re.S | re.M)


def sha12(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:12]


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def kind_of(u: str) -> str:
    if "独立した検証担当" in u:
        return "redteam"
    if "【新着ソース本文】" in u:
        return "ach"
    if "【ソース本文】" in u:
        return "ground"
    if "claim だけを書き直" in u:
        return "rewrite"
    return "other"


# ------------------------------------------------------------------ 抽出


def _ach_items(u: str, kind: str) -> tuple[str, list[str], list[dict[str, Any]]]:
    """(文脈の題, claim 群, 根拠の単位) を返す。根拠の単位 = {role, index|line, text}。"""
    if kind == "ach":
        title = re.search(r"継続追跡中の情勢\*\*「(.*?)」", u, re.S).group(1)  # type: ignore[union-attr]
        a, b = u.find("【新着ソース本文】"), u.find("【手順】")
    else:
        title = re.search(r"判定「(.*?)」を", u, re.S).group(1)  # type: ignore[union-attr]
        a, b = u.find("【ソース本文】"), u.find("【手順】")
    claims = [m.group(1).strip() for m in re.finditer(r"^- claim: (.*)$", u, re.M)][:1]
    items: list[dict[str, Any]] = []
    for m in SRC.finditer(u[a:b]):
        items.append({"role": "source", "index": int(m.group(1)), "head": m.group(2), "text": m.group(3)})
    pm = re.search(r"- 既存の主要証拠抜粋:\n((?:  - .*\n?)+)", u)
    if pm:
        for ln in pm.group(1).split("\n"):
            lm = re.match(r"  - \[(\w+)\] 「(.*)」\s*$", ln)
            if lm:
                items.append({"role": "prior", "line": ln, "head": lm.group(1), "text": lm.group(2)})
    return title, claims, items


def _redteam_items(u: str) -> list[tuple[str, list[str], list[dict[str, Any]]]]:
    out = []
    for m in re.finditer(r"\[(s-[0-9a-f]+)\] 主張: (.*?)\n  leading.*?証拠台帳:\n(.*?)(?=\n\n|\n\[s-|\Z)", u, re.S):
        lines = [ln for ln in m.group(3).split("\n") if ln.startswith("    - ")]
        items = [{"role": "ledger", "line": ln, "head": "", "text": re.sub(r"^    - \([^)]*\) ", "", ln)} for ln in lines]
        out.append((m.group(2).strip(), [], items))
    return out


def _rewrite_items(u: str) -> tuple[str, list[str], list[dict[str, Any]]]:
    q = re.search(r"継続追跡している情勢「(.*?)」の判定", u, re.S).group(1)  # type: ignore[union-attr]
    pc = re.search(r"- 前回の claim: (.*)", u)
    a = u.find("新しい見立ての根拠となった証拠 (抜粋):")
    items = []
    for ln in u[a:].split("\n")[1:]:
        lm = re.match(r"  - 「(.*)」\s*$", ln)
        if not lm:
            if items:
                break
            continue
        items.append({"role": "excerpt", "line": ln, "head": "", "text": lm.group(1)})
    return q, ([pc.group(1).strip()] if pc else []), items


def extract(row: dict[str, Any]) -> list[dict[str, Any]]:
    """行 → 文脈ごとの {ctx, claims, items}。"""
    u = row["messages"][0]["content"]
    k = kind_of(u)
    if k in ("ach", "ground"):
        t, cl, it = _ach_items(u, k)
        return [{"ctx": t, "claims": cl, "items": it}]
    if k == "redteam":
        return [{"ctx": t, "claims": cl, "items": it} for t, cl, it in _redteam_items(u)]
    if k == "rewrite":
        t, cl, it = _rewrite_items(u)
        return [{"ctx": t, "claims": cl, "items": it}]
    return []


def item_id(ctx: str, it: dict[str, Any]) -> str:
    body = it["text"][:400] if it["role"] == "source" else it["text"]
    return f"{it['role']}:{sha12(ctx + chr(0) + body)}"


def load_rows() -> dict[str, list[dict[str, Any]]]:
    return {n: c.read_jsonl(TD / f) for n, f in FILES.items()}


# ------------------------------------------------------------------ 1. units


def cmd_units() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    units: dict[str, dict[str, Any]] = {}
    for _n, rows in load_rows().items():
        for r in rows:
            for blk in extract(r):
                u = units.setdefault(blk["ctx"], {"ctx": blk["ctx"], "claims": [], "items": {}})
                for cl in blk["claims"]:
                    if cl and cl not in u["claims"] and len(u["claims"]) < 3:
                        u["claims"].append(cl)
                for it in blk["items"]:
                    u["items"].setdefault(item_id(blk["ctx"], it), it)
    # 本文は出力へ書かない。判定の材料は judge の段で教師ファイルから組み直す (id は決定論)
    summary = {"contexts": len(units), "items": sum(len(u["items"]) for u in units.values()),
               "by_role": dict(Counter(i["role"] for u in units.values() for i in u["items"].values()))}
    (OUT / "units_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
    print(summary)
    return 0


def build_units() -> dict[str, dict[str, Any]]:
    units: dict[str, dict[str, Any]] = {}
    for _n, rows in load_rows().items():
        for r in rows:
            for blk in extract(r):
                u = units.setdefault(blk["ctx"], {"ctx": blk["ctx"], "claims": [], "items": {}})
                for cl in blk["claims"]:
                    if cl and cl not in u["claims"] and len(u["claims"]) < 3:
                        u["claims"].append(cl)
                for it in blk["items"]:
                    u["items"].setdefault(item_id(blk["ctx"], it), it)
    return units


# ------------------------------------------------------------------ 2. judge

Verdict = Literal["direct", "indirect", "unrelated"]


class ItemVerdict(BaseModel):
    id: str
    verdict: Verdict
    reason: str


class RelevanceOut(BaseModel):
    items: list[ItemVerdict]


JUDGE_RUBRIC = """あなたは CTI の学習データの入力を点検する審査役です。「文脈」は CTI の分析台帳が追っている情勢 (事象の判定、または継続して追う問い) です。
文脈の題と、前回までの claim の例 (あれば) を渡します。続けて根拠の候補 (記事・抜粋・証拠の行) を渡すので、
**候補ごとに、文脈の問い・claim の判断に使える材料か**を、候補の内容だけから判定してください (分析の出力は見せません)。

判定は 3 つ:
- direct: 文脈と**同じ事案**、またはその続報・当事者の反応・同じ被害組織/攻撃者/脆弱性への直接の言及。問いの対象 (国・主体・対象) そのものの事案
- indirect: 同じ事案ではないが、**問いに関係する**。同じ種類の脅威が他の対象・他国に起きた事例で、問いの趨勢・能力・傾向を判断する材料になるもの、
  同じアクター/手口/脆弱性の前例 (【過去の文脈】)、問いの前提となる背景。サイバーの話であること、または問いの主題 (国家の動き等) に実質的に触れていること
- unrelated: 文脈の問い・claim の判断に使えない。**別の事案**で本件の判断に影響しない、問いの対象・脅威の種類と別の話、問いの主題に触れない一般ニュース、
  (サイバーの問いに対し) 物理的な軍事行動・政治論評・経済統計などサイバーに関係しないもの

注意:
- 境界は direct / indirect 側に倒さず、**問いの判断に使えるか**で決める。ただし「同じ国・同じ業界というだけ」で別事案なら、問いが国・業界の傾向を問うときだけ indirect、事象の判定なら unrelated
- 継続して追う問い (「〜は悪化しているか」「〜できるか」等) では、問いの対象国・主体のサイバー事案は direct、他国の同種のサイバー事案は indirect、サイバーでない事象は unrelated
- 候補の最初の 1,000 字までしか見せていない。見出しと冒頭から判断してよい
- reason は 40 字以内 (本文を長く写さない)。items は渡した候補の id を全件、1 件ずつ返す
"""


def _chunk_input(ctx: dict[str, Any], items: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    cand = []
    for iid, it in items:
        text = it["text"][:BODY_CHARS] if it["role"] == "source" else it["text"]
        cand.append({"id": iid, "種類": {"source": "記事", "prior": "既存の証拠抜粋", "ledger": "証拠台帳の行", "excerpt": "証拠の抜粋"}[it["role"]],
                     "見出し・出所": it["head"] if it["role"] == "source" else "", "内容": text})
    return {"文脈 (題)": ctx["ctx"], "前回までの claim の例": ctx["claims"] or ["なし"], "候補": cand}


def _chunks(units: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any], list[tuple[str, dict[str, Any]]]]]:
    out = []
    for ctx_key in sorted(units):
        u = units[ctx_key]
        items = sorted(u["items"].items())
        for i in range(0, len(items), CHUNK):
            out.append((f"{sha12(ctx_key)}:{i // CHUNK}", u, items[i : i + CHUNK]))
    return out


def _lock_run(fn: Any, owner: str) -> Any:
    sys.path.insert(0, str(c.ROOT))
    from scripts.replay._lock import AdjudicationLockBusyError, adjudication_lock

    while True:
        try:
            with adjudication_lock(c.ROOT / "data/eval/adjudication_s26_ach.lock", owner=owner):
                return fn()
        except AdjudicationLockBusyError:
            print("裁定のロックが塞がっている。待つ", flush=True)
            time.sleep(LOCK_WAIT_SECONDS)


def _ledger(stage: str, budget: Budget, rubric: str, effort: str) -> None:
    row = {"time": datetime.now(UTC).isoformat(), "item": ITEM, "stage": stage, "judge": "claude-code-bridge:opus", "effort": effort,
           "rubric": rubric, "opus_calls_charged": budget.used, "budget_limit": budget.limit, "cache_hits": budget.hits,
           "n_failed": budget.failed, "refused": budget.refused, "stopped": []}
    print(json.dumps(row, ensure_ascii=False), flush=True)
    c.append_jsonl(c.LEDGER, [row])
    c.append_jsonl(OUT / "opus_ledger.jsonl", [row])


def _used() -> int:
    p = OUT / "opus_ledger.jsonl"
    return sum(r["opus_calls_charged"] for r in c.read_jsonl(p)) if p.exists() else 0


def cmd_judge() -> int:
    units = build_units()
    chunks = _chunks(units)
    path = OUT / "relevance.jsonl"
    done = {r["chunk"] for r in c.read_jsonl(path) if r["ok"]} if path.exists() else set()
    todo = [x for x in chunks if x[0] not in done]
    print(f"chunks {len(chunks)} 済み {len(done)} 残り {len(todo)} 使用済 Opus {_used()}")
    rubric = f"{JUDGE_RUBRIC}\n<!-- {JUDGE_RUBRIC_ID} -->"
    for s in range(0, len(todo), CALLS_PER_LOCK):
        part = todo[s : s + CALLS_PER_LOCK]
        budget = Budget("judge", OPUS_CAP - _used())

        async def run_part(part: list[Any] = part, budget: Budget = budget) -> None:
            sem = asyncio.Semaphore(4)
            res: list[dict[str, Any]] = []

            async def one(cid: str, u: dict[str, Any], items: list[tuple[str, dict[str, Any]]]) -> None:
                async with sem:
                    v = await call("次の候補それぞれが、文脈の問い・claim の判断に使える材料かを判定してください。", _chunk_input(u, items), RelevanceOut,
                                   rubric=rubric, effort=c.EFFORT_OTHER, budget=budget, max_tokens=3000, dry=False)
                want = [i for i, _ in items]
                ok = v is not None and sorted(x.id for x in v.items) == sorted(want)
                res.append({"chunk": cid, "ok": ok, "ctx_sha": sha12(u["ctx"]), "items": [x.model_dump() for x in v.items] if v else []})

            try:
                await asyncio.gather(*(one(*x) for x in part))
            finally:
                c.append_jsonl(path, res)

        def go(budget: Budget = budget) -> None:
            try:
                asyncio.run(run_part())
            except StopError as exc:
                print("止めた:", exc)
            finally:
                _ledger("judge", budget, JUDGE_RUBRIC_ID, c.EFFORT_OTHER)

        _lock_run(go, f"{ITEM}:judge")
    return 0


def verdict_map() -> dict[str, dict[str, str]]:
    m: dict[str, dict[str, str]] = {}
    p = OUT / "relevance.jsonl"
    for r in c.read_jsonl(p) if p.exists() else []:
        if r["ok"]:
            for x in r["items"]:
                m[x["id"]] = {"verdict": x["verdict"], "reason": x["reason"]}
    return m


# ------------------------------------------------------------------ 3. rows


def row_findings(name: str, row: dict[str, Any], vm: dict[str, dict[str, str]]) -> dict[str, Any]:
    n_items = 0
    unrel: list[dict[str, Any]] = []
    indirect = 0
    missing = 0
    for bi, blk in enumerate(extract(row)):
        for it in blk["items"]:
            n_items += 1
            v = vm.get(item_id(blk["ctx"], it))
            if v is None:
                missing += 1
                continue
            if v["verdict"] == "unrelated":
                unrel.append({"block": bi, "role": it["role"], "index": it.get("index"), "line": it.get("line"), "id": item_id(blk["ctx"], it), "reason": v["reason"]})
            elif v["verdict"] == "indirect":
                indirect += 1
    return {"file": name, "input_sha": row["meta"].get("input_sha"), "kind": kind_of(row["messages"][0]["content"]), "n_items": n_items,
            "n_unrelated": len(unrel), "n_indirect": indirect, "missing": missing, "unrelated": unrel}


def cmd_rows() -> int:
    vm = verdict_map()
    per_file: dict[str, list[dict[str, Any]]] = {}
    for n, rows in load_rows().items():
        per_file[n] = [row_findings(n, r, vm) for r in rows]
    summary: dict[str, Any] = {}
    for n, fs in per_file.items():
        src_items = [x for f in fs for x in f["unrelated"] if x["role"] in ("source", "ledger", "excerpt")]
        summary[n] = {
            "rows": len(fs), "rows_with_unrelated": sum(f["n_unrelated"] > 0 for f in fs),
            "rate_rows": round(sum(f["n_unrelated"] > 0 for f in fs) / max(len(fs), 1), 3),
            "items": sum(f["n_items"] for f in fs), "items_unrelated": sum(f["n_unrelated"] for f in fs),
            "rate_items": round(sum(f["n_unrelated"] for f in fs) / max(sum(f["n_items"] for f in fs), 1), 3),
            "items_indirect": sum(f["n_indirect"] for f in fs), "items_missing_verdict": sum(f["missing"] for f in fs),
            "rows_all_unrelated": sum(f["n_items"] > 0 and f["n_unrelated"] == f["n_items"] for f in fs), "_src_unrelated": len(src_items),
        }
    (OUT / "rows.json").write_text(json.dumps(per_file, ensure_ascii=False, indent=1), "utf-8")
    (OUT / "summary_relevance.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


# ------------------------------------------------------------------ 4. cap-audit (型 D の未監査行の内容監査)


def _cap_key(r: dict[str, Any]) -> str:
    m = r["meta"]
    return str(m.get("key") or m.get("source_id") or m.get("pair_id") or m["input_sha"][:16])


def cap_unaudited() -> list[dict[str, Any]]:
    seen = {x["key"] for x in c.read_jsonl(c.OUT_DIR / "rebuild2" / "items.jsonl") if x["teacher"] == "ach_capability"}
    return [r for r in c.read_jsonl(TD / FILES["ach_capability_s26"]) if _cap_key(r) not in seen]


def cmd_cap_audit() -> int:
    rows = cap_unaudited()
    print("未監査", len(rows))
    p1, cf = OUT / "cap_pass1.jsonl", OUT / "cap_confirm.jsonl"
    rubric1 = f"{c.OTHER_RUBRIC}\n<!-- {c.OTHER_RUBRIC_ID} -->"
    rubric2 = f"{c.CONFIRM_RUBRIC}\n<!-- {c.CONFIRM_RUBRIC_ID} -->"

    def inputs(r: dict[str, Any]) -> dict[str, Any]:
        m = c.other_material(r)
        return {"課題": c.task_of(r), "入力": m["input"], "教師の出力": m["output"]}

    def stage(name: str, fn: Any) -> None:
        budget = Budget(name, OPUS_CAP - _used())

        def go() -> None:
            try:
                asyncio.run(fn(budget))
            except StopError as exc:
                print("止めた:", exc)
            finally:
                _ledger(name, budget, f"{c.OTHER_RUBRIC_ID}+{c.CONFIRM_RUBRIC_ID}", c.EFFORT_OTHER)

        _lock_run(go, f"{ITEM}:{name}")

    async def pass1(budget: Budget) -> None:
        done = {r["key"] for r in c.read_jsonl(p1) if r["ok"]} if p1.exists() else set()
        sem = asyncio.Semaphore(4)
        res: list[dict[str, Any]] = []

        async def one(r: dict[str, Any]) -> None:
            async with sem:
                v = await call(c.QUESTIONS[("other", 1)], inputs(r), c.OtherAudit, rubric=rubric1, effort=c.EFFORT_OTHER, budget=budget, max_tokens=3000, dry=False)
            res.append({"key": _cap_key(r), "input_sha": r["meta"]["input_sha"], "ok": v is not None, "result": v.model_dump() if v else None})

        try:
            await asyncio.gather(*(one(r) for r in rows if _cap_key(r) not in done))
        finally:
            c.append_jsonl(p1, res)

    async def confirm(budget: Budget) -> None:
        by = {_cap_key(r): r for r in rows}
        done = {r["key"] for r in c.read_jsonl(cf) if r["ok"]} if cf.exists() else set()
        targets = [r for r in c.read_jsonl(p1) if r["ok"] and r["key"] not in done and any(f["severity"] == "重い" for f in r["result"]["findings"])]
        sem = asyncio.Semaphore(4)
        res: list[dict[str, Any]] = []

        async def one(t: dict[str, Any]) -> None:
            heavy = [f for f in t["result"]["findings"] if f["severity"] == "重い"]
            fnd = [{"id": f"指摘{n + 1}", "kind": f["kind"], "quote": f["quote"], "reason": f["reason"]} for n, f in enumerate(heavy)]
            async with sem:
                v = await call(c.QUESTIONS[("confirm", 1)], {**inputs(by[t["key"]]), "指摘": fnd}, c.ConfirmVerdict, rubric=rubric2, effort=c.EFFORT_OTHER, budget=budget, max_tokens=2000, dry=False)
            res.append({"key": t["key"], "ok": v is not None, "heavy": heavy, "result": v.model_dump() if v else None})

        try:
            await asyncio.gather(*(one(t) for t in targets))
        finally:
            c.append_jsonl(cf, res)

    stage("cap-audit-pass1", pass1)
    stage("cap-audit-confirm", confirm)
    return 0


def cap_confirmed() -> dict[str, list[str]]:
    """key → 確認された重い違反の理由 (短文)。"""
    out: dict[str, list[str]] = {}
    p = OUT / "cap_confirm.jsonl"
    for r in c.read_jsonl(p) if p.exists() else []:
        if not r["ok"]:
            continue
        for h, v in zip(r["heavy"], r["result"]["items"], strict=False):
            if v["verdict"] == "重い違反":
                out.setdefault(r["key"], []).append(f"[{h['kind']}] 「{h['quote']}」: {h['reason']}")
    return out


# ------------------------------------------------------------------ 5. regen

ACH_PREFIX = "[task: ach]\n"
AUX_PREFIX = "[task: ach_aux]\n"


def strip_user(user: str, kind: str, drop_idx: set[int], drop_lines: set[str], drop_ledger: set[str]) -> str | None:
    """無関係な根拠を外した入力を返す。外すと根拠が残らないなら None。"""
    if kind in ("ach", "ground"):
        mark, end = ("【新着ソース本文】", "【手順】") if kind == "ach" else ("【ソース本文】", "【手順】")
        a = user.find(mark)
        b = user.find(end, a)
        sec = user[a:b]
        first = sec.find("--- [")
        head, blocks = sec[:first], list(SRC.finditer(sec[first:]))
        keep = [m for m in blocks if int(m.group(1)) not in drop_idx]
        if not keep:
            return None
        trailer = sec[first + blocks[-1].end() :] if blocks else ""
        body = "".join(f"--- [{n}] {m.group(2)} ---\n{m.group(3)}" for n, m in enumerate(keep, 1))
        new = user[:a] + head + body + trailer + user[b:]
        for ln in drop_lines:
            new = new.replace(ln + "\n", "", 1)
        return new
    lines = user.split("\n")
    if kind == "rewrite":
        kept = [ln for ln in lines if ln not in drop_lines]
        evid = [ln for ln in kept if re.match(r"  - 「", ln)]
        return "\n".join(kept) if evid else None
    # redteam: 無関係な台帳の行を外し、台帳が空になった判定は一覧から外す
    new = user
    for ln in drop_ledger:
        new = new.replace(ln + "\n", "", 1).replace(ln, "", 1)
    return new


def _hyp_ids() -> list[str]:
    from src.synthesis.grounded.hypotheses import _BY_ID

    return sorted(_BY_ID)


REGEN_RUBRIC_ID = "s26-ach-evidence-fix-v1"
MAX_ATTEMPTS = 3
REGEN_PER_LOCK = 30


def _mods() -> dict[str, Any]:
    for d in ("data/mlx", "data/mlx/s24b", "data/mlx/s24_teacher", "data/mlx/s24b_aux", "data/mlx/s26_teacher"):
        sys.path.insert(0, str(c.ROOT / d))
    import ach_aux as ax
    import build_ach_standing as ba
    import claim_rewrite_standing as crs
    import adjudication_cache as ac

    ac.CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    return {"ax": ax, "ba": ba, "crs": crs, "ac": ac}


def _body(user: str) -> str:
    return user.split("\n", 1)[1] if user.lstrip().startswith("[task:") else user


async def _gen(m: dict[str, Any], budget: Budget, kind: str, user: str, is_cap: bool, is_s26_rewrite: bool, feedback0: list[str]) -> dict[str, Any]:
    ax, ba, crs, ac = m["ax"], m["ba"], m["crs"], m["ac"]
    d_add = ""
    if is_cap:
        sys.path.insert(0, str(c.ROOT / "data/mlx/s26_teacher"))
        d_add = ("\nこの問いは型 D「能力」(実証か主張か) です。主張 (自称・国営メディア・匿名の当局者・推測の論説) を実証と読まない。"
                 "観測が無いことを「能力なし」と読まない (能力なし・以前から保有も断定であり、根拠が要る)。"
                 "attribution_basis は誰がその評価・主張をしたかで選び、報道が政府・ベンダーの技術分析を正確に伝えているときだけ"
                 " govt_confirmed / vendor_confirmed を付ける。")
    body = _body(user)
    if kind == "ach":
        schema, rub = ba.Gen, ba.GEN_RUBRIC + d_add
        if "継続して追う問い" in user:  # 常設の問い = 元の生成 (build_ach_standing) の検査 (主語・オウム返し・台帳内部の文を含む)
            chk = lambda out: ba.machine_problems({"user": user}, out)  # noqa: E731
        else:  # 事象の ACH = 元の点検 (ach_fix_s24) の機械検査
            import ach_fix_s24 as fx
            from src.assessment.claim_guard import internal_claim_text

            chk = lambda out: fx.mechanical_problems(user, out) + ([f"claim に台帳内部の文: {internal_claim_text(out['claim'])}"] if internal_claim_text(str(out.get("claim") or "")) else [])  # noqa: E731
        done = lambda out: json.dumps(out, ensure_ascii=False)  # noqa: E731
    elif kind == "ground":
        schema, rub = ax.GroundOut, ax.GROUND_RUBRIC + d_add
        chk = lambda out: ax.check_ground({"prompt": body}, out)  # noqa: E731
        done = ax.completion
    elif kind == "redteam":
        ids = re.findall(r"^\[(s-[0-9a-f]+)\] 主張:", body, re.M)
        leads = dict(re.findall(r"^\[(s-[0-9a-f]+)\] 主張:.*?\n  leading: (\w+)", body, re.M | re.S))
        row = {"judgments": [{"id": i, "leading": leads.get(i, "")} for i in ids]}
        schema, rub = ax.AdvOut, ax.ADV_RUBRIC.format(hyps=", ".join(_hyp_ids()))
        chk = lambda out: ax.check_adv(row, out)  # noqa: E731
        done = ax.completion
    else:
        q = re.search(r"継続追跡している情勢「(.*?)」の判定", body, re.S)
        pc = re.search(r"- 前回の claim: (.*)", body)
        row = {"question": q.group(1) if q else "", "prev_claim": pc.group(1) if pc else ""}
        schema = ax.ClaimOut
        rub = (crs.GEN_RUBRIC_V4 + f"\n({crs.GEN_RUBRIC_V4_ID})") if is_s26_rewrite else ax.REWRITE_RUBRIC
        chk = lambda out: ax.check_rewrite(row, out)  # noqa: E731
        done = ax.completion
    feedback, prev = list(feedback0), None
    for attempt in range(MAX_ATTEMPTS):
        inputs: dict[str, Any] = {} if not feedback else {"前回の出力": prev, "機械検査・監査の指摘 (直して全体を出し直す)": feedback}
        budget.charge()
        v = await ac.adjudicate(body, inputs, schema, rubric=f"{REGEN_RUBRIC_ID}\n{rub}" + (f" [試行{attempt + 1}]" if attempt else ""),
                                judge=c.JUDGE, effort=c.EFFORT_OTHER, max_tokens=8000)
        if v is None:
            return {"failed": True, "problems": ["生成が返らない"]}
        out = v.model_dump()
        left = chk(out)
        if not left:
            return {"output": done(out), "attempts": attempt + 1, "calls": attempt + 1}
        prev, feedback = out, left
    return {"failed": True, "problems": feedback}


def _triggers(f: dict[str, Any]) -> bool:
    """再生成の引き金 = 記事・台帳の行・証拠の抜粋が無関係。既存の証拠抜粋 (prior) だけの無関係は引き金にしない (見出しの無い断片で、対象不明と無関係を分けられない)。"""
    return any(u["role"] != "prior" for u in f["unrelated"])


def regen_targets() -> list[dict[str, Any]]:
    """input_sha ごとの再生成の対象 (ach_s24b と ach_s24_orig_excerpt は同じ入力なので 1 件)。"""
    per_file = json.loads((OUT / "rows.json").read_text("utf-8"))
    rows = load_rows()
    cap_fb = cap_confirmed()
    by: dict[str, dict[str, Any]] = {}
    for n, fs in per_file.items():
        for f, r in zip(fs, rows[n], strict=True):
            fb = cap_fb.get(_cap_key(r), []) if n == "ach_capability_s26" else []
            if not _triggers(f) and not fb:
                continue
            t = by.setdefault(f["input_sha"], {"input_sha": f["input_sha"], "files": [], "row": r, "unrelated": f["unrelated"], "feedback": fb, "is_cap": n == "ach_capability_s26",
                                               "is_s26_rewrite": n == "claim_rewrite_standing_s26"})
            t["files"].append(n)
    return list(by.values())


def cmd_regen() -> int:
    m = _mods()
    path = OUT / "regen.jsonl"
    done = {r["input_sha"] for r in c.read_jsonl(path)} if path.exists() else set()
    todo = [t for t in regen_targets() if t["input_sha"] not in done]
    print("再生成の対象", len(todo), "済み", len(done))
    for s in range(0, len(todo), REGEN_PER_LOCK):
        part = todo[s : s + REGEN_PER_LOCK]
        budget = Budget("regen", OPUS_CAP - _used())

        async def run_part(part: list[Any] = part, budget: Budget = budget) -> None:
            sem = asyncio.Semaphore(3)
            res: list[dict[str, Any]] = []

            async def one(t: dict[str, Any]) -> None:
                r = t["row"]
                user = r["messages"][0]["content"]
                kind = kind_of(user)
                drop_idx = {x["index"] for x in t["unrelated"] if x["role"] == "source"}
                drop_lines = {x["line"] for x in t["unrelated"] if x["role"] in ("prior", "excerpt")}
                drop_ledger = {x["line"] for x in t["unrelated"] if x["role"] == "ledger"}
                new = strip_user(user, kind, drop_idx, drop_lines, drop_ledger)
                rec: dict[str, Any] = {"input_sha": t["input_sha"], "files": t["files"], "kind": kind, "removed": len(t["unrelated"]), "feedback_n": len(t["feedback"])}
                if new is None:
                    res.append({**rec, "status": "dropped", "reason": "全ての根拠が無関係 (残る根拠なし)"})
                    return
                async with sem:
                    g = await _gen(m, budget, kind, new, t["is_cap"], t["is_s26_rewrite"], t["feedback"])
                if g.get("failed"):
                    res.append({**rec, "status": "dropped", "reason": "再生成が検査を通らない", "problems": g["problems"][:5]})
                else:
                    res.append({**rec, "status": "fixed", "new_user": new, "new_output": g["output"], "attempts": g["attempts"]})

            try:
                await asyncio.gather(*(one(t) for t in part))
            finally:
                c.append_jsonl(path, res)

        def go(budget: Budget = budget) -> None:
            try:
                asyncio.run(run_part())
            except StopError as exc:
                print("止めた:", exc)
            finally:
                _ledger("regen", budget, REGEN_RUBRIC_ID, c.EFFORT_OTHER)

        _lock_run(go, f"{ITEM}:regen")
    return 0


def cmd_write() -> int:
    regen = {r["input_sha"]: r for r in c.read_jsonl(OUT / "regen.jsonl")}
    rows = load_rows()
    per_file = json.loads((OUT / "rows.json").read_text("utf-8"))
    cap_fb = cap_confirmed()
    manifest: dict[str, Any] = {"item": ITEM, "made_at": datetime.now(UTC).isoformat(), "files": {}}
    for n, rs in rows.items():
        out_rows: list[dict[str, Any]] = []
        replaced, dropped = [], []
        for f, r in zip(per_file[n], rs, strict=True):
            fb = n == "ach_capability_s26" and _cap_key(r) in cap_fb
            g = regen.get(f["input_sha"]) if (_triggers(f) or fb) else None
            if g is None:
                out_rows.append(r)
            elif g["status"] == "dropped":
                dropped.append({"input_sha": f["input_sha"], "reason": g["reason"], "removed": g["removed"]})
            else:
                aids = list(r["meta"].get("article_ids") or [])
                n_src = sum(it["role"] == "source" for it in extract(r)[0]["items"]) if extract(r) else 0
                rm_idx = {x["index"] for x in f["unrelated"] if x["role"] == "source"}
                ids_meta: dict[str, Any] = {}
                if aids and len(aids) == n_src:
                    ids_meta = {"article_ids": [a for i, a in enumerate(aids, 1) if i not in rm_idx], "article_ids_removed": [a for i, a in enumerate(aids, 1) if i in rm_idx]}
                elif aids:
                    ids_meta = {"article_ids_unmapped": True}  # 記事 id の数と入力の記事ブロックの数が合わず対応できない
                pp = {"postprocess_pending": "型 D の本番の確度の後処理 (final_confidence・型 D の上限)・d_problems・check_a は未適用"} if n == "ach_capability_s26" else {}
                new_meta = {**r["meta"], **ids_meta, "input_sha_before_evfix": f["input_sha"], "input_sha": sha(g["new_user"]),
                            "evidence_fix": {"rubric": REGEN_RUBRIC_ID, "removed_unrelated": g["removed"], "content_audit_fix": fb, "attempts": g["attempts"], **pp}}
                msgs = [{**r["messages"][0], "content": g["new_user"]}, {**r["messages"][1], "content": g["new_output"]}]
                out_rows.append({**{k: v for k, v in r.items() if k not in ("messages", "meta")}, "messages": msgs, "meta": new_meta})
                replaced.append({"input_sha_before": f["input_sha"], "input_sha_after": new_meta["input_sha"], "removed": g["removed"], **({"unmapped_article_ids": True} if ids_meta.get("article_ids_unmapped") else {}), **({"postprocess": "未適用"} if pp else {})})
        stem = FILES[n].removesuffix(".jsonl")
        dest = TD / f"{stem}_evfix.jsonl"
        body = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out_rows)
        dest.write_text(body, "utf-8")
        manifest["files"][dest.name] = {"source": FILES[n], "source_sha256": c.sha256_file(TD / FILES[n]), "sha256": c.sha256_text(body),
                                        "rows_before": len(rs), "rows_after": len(out_rows), "replaced": replaced, "dropped": dropped}
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: {x: v[x] for x in ("rows_before", "rows_after", "sha256")} | {"replaced": len(v["replaced"]), "dropped": len(v["dropped"])} for k, v in manifest["files"].items()}, ensure_ascii=False, indent=1))
    return 0



# ------------------------------------------------------------------ 6. noupdate (根拠が全部無関係な行 = 「動かさない」正解に直す)

NOUPDATE_CAP = 380  # 250 + 追加 130 (11-12)
NOUPDATE_RUBRIC_ID = "s26-ach-noupdate-v1"
NOUPDATE_RUBRIC = (
    "あなたは CTI のシニア分析官です。上の問い (学習入力) の指示にそのまま従い、出力 JSON を 1 つ作ります。"
    "ただし、このプロンプトの新着ソースは**すべて情勢の問い・claim と無関係と確定済み**です。無関係な根拠で判定を動かさない答えを作ります。\n"
    "- evidence は空配列 (無関係な記事から根拠を採らない)。\n"
    "- 前回判定がある場合: hypotheses は前回の ACH 集計の値をそのまま (全仮説、整合/反整合とも不変)、leading_hypothesis・confidence・claim・claim_type は前回判定のまま、"
    "fired_indicators は空、scope_expanded は false。\n"
    "- 前回判定が無い (ソースだけで判定する) 形の場合: hypotheses はメニュー全仮説を 0/0、leading_hypothesis はメニューから 1 つ、confidence は low、claim_type は指示に従う。\n"
    "- implication に「新着の記事は問いと無関係のため、判定を動かさない」旨を日本語 1〜2 文で書く。key_assumptions / missing_evidence / indicators は各 1〜3 件の日本語"
    " (indicators は前回の指標から選んでよい)。入力に無い事実を足さない。"
)


class NoUpdateCheck(BaseModel):
    id: str
    sources_all_unrelated: bool
    hold_correct: bool
    reason: str


class NoUpdateOut(BaseModel):
    items: list[NoUpdateCheck]


NOUPDATE_CHECK_RUBRIC = (
    "あなたは CTI の学習データの審査役です。各件は (a) 情勢の題・前回の判定・新着ソースを含む入力 と (b) 教師の出力 です。"
    "教師の出力は『新着ソースはすべて問いと無関係なので判定を動かさない (evidence 空・前回の集計/確度/claim 据え置き)』という形です。次を独立に判定します。\n"
    "- sources_all_unrelated: 入力の新着ソースが**本当にすべて**、情勢の問い・claim の判断に使えないか (同じ事案・問いの対象・同種の関連事例が 1 件でもあれば false)\n"
    "- hold_correct: 出力が据え置きの形として正しいか (evidence が空、前回から集計・leading・確度・claim が動いていない、理由が無関係である旨、入力に無い事実が無い)\n"
    "items は渡した id を全件 1 件ずつ、reason は 60 字以内。"
)


def _prior_of(user: str) -> dict[str, Any]:
    _mods()
    import ach_fix_s24 as fx

    ctx = fx.parse_prompt(user)
    lead = re.search(r"- leading 仮説: (\w+) / 確度: (\w+)", user)
    cl = re.search(r"^- claim: (.*)$", user, re.M)
    return {"prior": ctx["prior"], "menu": ctx["menu"], "leading": lead.group(1) if lead else None, "conf": lead.group(2) if lead else None,
            "claim": cl.group(1).strip() if cl else None}


def hold_problems(kind: str, user: str, out: dict[str, Any]) -> list[str]:
    probs: list[str] = []
    if out["evidence"]:
        probs.append("evidence が空でない (無関係な根拠は採らない)")
    if "据え置" in "" or not str(out.get("implication") or "").strip():
        probs.append("implication が空 (無関係な旨を書く)")
    if kind == "ground":
        if any(h["consistent"] or h["inconsistent"] for h in out["hypotheses"]):
            probs.append("hypotheses の集計が 0/0 でない")
        if out["confidence"] != "low":
            probs.append("confidence が low でない")
        return probs
    pr = _prior_of(user)
    if pr["leading"] is None:
        return probs
    hyp = {h["hypothesis"]: (h["consistent"], h["inconsistent"]) for h in out["hypotheses"]}
    for h, v in pr["prior"].items():
        if hyp.get(h) != v:
            probs.append(f"{h} の集計が前回 {v} から動いている")
    if out["leading_hypothesis"] != pr["leading"]:
        probs.append("leading が前回から動いている")
    if out["confidence"] != pr["conf"]:
        probs.append("confidence が前回から動いている")
    from src.assessment.claim_guard import internal_claim_text as _ict

    if pr["claim"] and not pr["claim"].startswith("(前回の答え") and not _ict(pr["claim"]) and out["claim"].strip() != pr["claim"]:
        probs.append("claim が前回と違う (据え置く)")
    if out["fired_indicators"]:
        probs.append("fired_indicators が空でない")
    if out["scope_expanded"]:
        probs.append("scope_expanded が true")
    return probs


def _used_new() -> int:
    p = OUT / "opus_ledger.jsonl"
    return sum(r["opus_calls_charged"] for r in c.read_jsonl(p) if str(r["stage"]).startswith("noupdate")) if p.exists() else 0


def noupdate_targets() -> list[dict[str, Any]]:
    reg = [r for r in c.read_jsonl(OUT / "regen.jsonl") if r["status"] == "dropped" and r.get("reason", "").startswith("全ての根拠") and r["kind"] in ("ach", "ground")]
    rows = load_rows()
    by_sha: dict[str, dict[str, Any]] = {}
    for n, rs in rows.items():
        for r in rs:
            by_sha.setdefault(r["meta"].get("input_sha"), {"row": r, "files": []})["files"].append(n)
    out = []
    for g in reg:
        e = by_sha[g["input_sha"]]
        out.append({"input_sha": g["input_sha"], "kind": g["kind"], "row": e["row"], "files": e["files"], "is_cap": "ach_capability_s26" in e["files"],
                    "claim_state": claim_state(g["kind"], e["row"]["messages"][0]["content"])})
    return out


def claim_state(kind: str, user: str) -> str:
    """前回の claim の状態: ok / placeholder (破棄済み) / internal (台帳内部の文) / bad_subject (問いの主語に答えていない = 前回の claim 自体が誤り)。"""
    if kind != "ach":
        return "ok"
    _mods()
    from src.assessment.claim_guard import claim_mentions_subject, internal_claim_text, question_subject_nations

    cl = re.search(r"^- claim: (.*)$", user, re.M)
    if not cl:
        return "ok"
    claim = cl.group(1).strip()
    if claim.startswith("(前回の答え"):
        return "placeholder"
    if internal_claim_text(claim):
        return "internal"
    if "継続して追う問い" in user:
        q = re.search(r"継続して追う問い\*\*である:\n「(.*?)」", user, re.S)
        subj = question_subject_nations(q.group(1)) if q else None
        if subj and not claim_mentions_subject(claim, subj):
            return "bad_subject"
    return "ok"


def _stage(name: str, fn: Any) -> None:
    budget = Budget(name, NOUPDATE_CAP - _used_new())

    def go() -> None:
        try:
            asyncio.run(fn(budget))
        except StopError as exc:
            print("止めた:", exc)
        finally:
            _ledger(name, budget, f"{NOUPDATE_RUBRIC_ID}", c.EFFORT_OTHER)

    for i in range(0, 1):
        _lock_run(go, f"{ITEM}:{name}")


def cmd_noupdate_gen() -> int:
    m = _mods()
    ax, ba, ac = m["ax"], m["ba"], m["ac"]
    path = OUT / "noupdate_gen.jsonl"
    done = {r["input_sha"] for r in c.read_jsonl(path)} if path.exists() else set()
    all_t = noupdate_targets()
    excl = [{"input_sha": t["input_sha"], "files": t["files"], "reason": "前回の claim が問いの主語に答えていない (据え置くと誤りを教える)"} for t in all_t if t["claim_state"] == "bad_subject"]
    (OUT / "noupdate_excluded.json").write_text(json.dumps(excl, ensure_ascii=False, indent=1), "utf-8")
    todo = [t for t in all_t if t["input_sha"] not in done and t["claim_state"] != "bad_subject"]
    print("対象", len(todo), "済み", len(done), "除外 (前回の claim が誤り)", len(excl))
    import ach_fix_s24 as fx
    from src.assessment.claim_guard import internal_claim_text

    async def run_all(budget: Budget) -> None:
        sem = asyncio.Semaphore(3)
        res: list[dict[str, Any]] = []

        async def one(t: dict[str, Any]) -> None:
            user = t["row"]["messages"][0]["content"]
            body = _body(user)
            kind = t["kind"]
            if kind == "ach":
                schema = ba.Gen
                std = "継続して追う問い" in user
                base_chk = (lambda o: ba.machine_problems({"user": user}, o)) if std else (
                    lambda o: fx.mechanical_problems(user, o) + ([f"claim に台帳内部の文: {internal_claim_text(o['claim'])}"] if internal_claim_text(str(o.get("claim") or "")) else []))
                rub = ba.GEN_RUBRIC + "\n" + NOUPDATE_RUBRIC
                if t["claim_state"] == "internal":
                    rub += "\nただし前回の claim には台帳内部の文 (新着・今回・記事・ソース・根拠への言及) が混じっている。claim は、前回の claim から内部の文を除いた**同じ見立て**を、問いへの答えの文として書く (見立てを変えない)。"
                elif t["claim_state"] == "placeholder":
                    rub += "\n前回の claim は破棄済みの印になっている。前回の leading・確度・集計に合う、問いへの答えの文を 1 文で新しく書く (見立てを強めない)。"
                done_fn = lambda o: json.dumps(o, ensure_ascii=False)  # noqa: E731
            else:
                schema = ax.GroundOut
                base_chk = lambda o: ax.check_ground({"prompt": body}, o)  # noqa: E731
                rub = ax.GROUND_RUBRIC + "\n" + NOUPDATE_RUBRIC
                done_fn = ax.completion
            feedback: list[str] = []
            prev = None
            async with sem:
                for attempt in range(MAX_ATTEMPTS):
                    inputs = {} if not feedback else {"前回の出力": prev, "検査の指摘 (直して全体を出し直す)": feedback}
                    budget.charge()
                    v = await ac.adjudicate(body, inputs, schema, rubric=f"{NOUPDATE_RUBRIC_ID}\n{rub}" + (f" [試行{attempt + 1}]" if attempt else ""),
                                            judge=c.JUDGE, effort=c.EFFORT_OTHER, max_tokens=8000)
                    if v is None:
                        res.append({"input_sha": t["input_sha"], "kind": kind, "files": t["files"], "ok": False, "problems": ["生成が返らない"]})
                        return
                    out = v.model_dump()
                    left = base_chk(out) + hold_problems(kind, user, out)
                    if not left:
                        res.append({"input_sha": t["input_sha"], "kind": kind, "files": t["files"], "ok": True, "output": done_fn(out), "attempts": attempt + 1})
                        return
                    prev, feedback = out, left
            res.append({"input_sha": t["input_sha"], "kind": kind, "files": t["files"], "ok": False, "problems": feedback[:5]})

        try:
            await asyncio.gather(*(one(t) for t in todo))
        finally:
            c.append_jsonl(path, res)

    # 30 件ずつロックを取り直す
    for i in range(0, len(todo), 30):
        part = todo[i : i + 30]
        todo_part = part

        async def run_part(budget: Budget, part: list[Any] = todo_part) -> None:
            nonlocal todo
            saved, todo = todo, part
            try:
                await run_all(budget)
            finally:
                todo = saved

        _stage("noupdate-gen", run_part)
    return 0


def _check_input(t: dict[str, Any], gen: dict[str, Any]) -> dict[str, Any]:
    user = t["row"]["messages"][0]["content"]
    k = t["kind"]
    _title, claims, items = (_ach_items(user, "ach") if k == "ach" else _ach_items(user, "ground"))
    srcs = [{"見出し・出所": it["head"], "内容": it["text"][:600]} for it in items if it["role"] == "source"]
    return {"id": t["input_sha"][:12], "題": _title, "前回の claim": claims or ["なし"], "新着ソース": srcs, "教師の出力": gen["output"]}


def cmd_noupdate_check() -> int:
    gens = {g["input_sha"]: g for g in c.read_jsonl(OUT / "noupdate_gen.jsonl") if g["ok"]}
    tmap = {t["input_sha"]: t for t in noupdate_targets()}
    path = OUT / "noupdate_check.jsonl"
    done = {r["id"] for r in c.read_jsonl(path)} if path.exists() else set()
    todo = [s for s in sorted(gens) if s[:12] not in done]
    batches = [todo[i : i + 4] for i in range(0, len(todo), 4)]
    print("確認の対象", len(todo), "呼び出し", len(batches))
    rubric = f"{NOUPDATE_CHECK_RUBRIC}\n<!-- {NOUPDATE_RUBRIC_ID}-check -->"

    async def run_all(budget: Budget) -> None:
        sem = asyncio.Semaphore(3)
        res: list[dict[str, Any]] = []

        async def one(b: list[str]) -> None:
            inp = {"件": [_check_input(tmap[s], gens[s]) for s in b]}
            async with sem:
                v = await call("次の各件が、新着ソースがすべて無関係で、出力が据え置きの形として正しいかを判定してください。", inp, NoUpdateOut, rubric=rubric, effort=c.EFFORT_OTHER,
                               budget=budget, max_tokens=3000, dry=False)
            if v and sorted(x.id for x in v.items) == sorted(s[:12] for s in b):
                res.extend({"id": x.id, **x.model_dump(exclude={"id"})} for x in v.items)

        try:
            await asyncio.gather(*(one(b) for b in batches))
        finally:
            c.append_jsonl(path, res)

    _stage("noupdate-check", run_all)
    return 0


def natural_hold_rates() -> dict[str, Any]:
    """元の教師 (外した行・直した行を含む全行) のうち、元から evidence が空・据え置きの行の数。ach 形式 (前回判定つき) の行だけ。"""
    out: dict[str, Any] = {}
    for n, rs in load_rows().items():
        k = Counter()
        for r in rs:
            u = r["messages"][0]["content"]
            if kind_of(u) != "ach":
                continue
            try:
                o = json.loads(r["messages"][1]["content"])
            except json.JSONDecodeError:
                continue
            pr = _prior_of(u)
            k["ach_rows"] += 1
            empty = not o.get("evidence")
            held = bool(pr["leading"]) and o.get("leading_hypothesis") == pr["leading"] and o.get("confidence") == pr["conf"] and not o.get("fired_indicators") and not o.get("scope_expanded")
            k["evidence_empty"] += empty
            k["held_judgment (leading・確度不変・指標発火なし・拡大なし)"] += held
            k["empty_and_held"] += empty and held
        out[n] = dict(k)
    return out


def cmd_noupdate_write() -> int:
    excl = {x["input_sha"]: x["reason"] for x in json.loads((OUT / "noupdate_excluded.json").read_text("utf-8"))}
    gens = {g["input_sha"]: g for g in c.read_jsonl(OUT / "noupdate_gen.jsonl") if g["ok"]}
    chk = {r["id"]: r for r in c.read_jsonl(OUT / "noupdate_check.jsonl")}
    tmap = {t["input_sha"]: t for t in noupdate_targets()}
    rows = load_rows()
    ok_sha, ng = set(), []
    for s, t in tmap.items():
        g, k = gens.get(s), chk.get(s[:12])
        if g is None:
            ng.append({"input_sha": s, "reason": excl.get(s) or "据え置きの生成が検査を通らない"})
        elif k is None or not (k["sources_all_unrelated"] and k["hold_correct"]):
            ng.append({"input_sha": s, "reason": "盲検の確認で不合格 (無関係でない・据え置きが誤り)" if k else "確認が未完了"})
        else:
            ok_sha.add(s)
    manifest: dict[str, Any] = {"item": ITEM + "-NOUPDATE", "made_at": datetime.now(UTC).isoformat(), "files": {}, "natural_hold_rates_original": natural_hold_rates()}
    reg_all = {r["input_sha"]: r for r in c.read_jsonl(OUT / "regen.jsonl")}
    for n, rs in rows.items():
        out_rows, failed = [], []
        for r in rs:
            s = r["meta"].get("input_sha")
            if s in ok_sha and n in tmap[s]["files"]:
                g = gens[s]
                pp = {"postprocess_pending": "型 D の本番の確度の後処理は未適用"} if n == "ach_capability_s26" else {}
                meta = {**r["meta"], "evidence_fix": {"rubric": NOUPDATE_RUBRIC_ID, "kind": "noupdate", "attempts": g["attempts"], **pp}}
                out_rows.append({**{k: v for k, v in r.items() if k not in ("messages", "meta")}, "messages": [r["messages"][0], {**r["messages"][1], "content": g["output"]}], "meta": meta})
            elif s in tmap and s not in ok_sha:
                failed.append({"input_sha": s, "reason": excl.get(s) or next(x["reason"] for x in ng if x["input_sha"] == s)})
            elif reg_all.get(s, {}).get("status") == "dropped" and reg_all[s]["kind"] == "rewrite":
                failed.append({"input_sha": s, "reason": "claim の書き直しは根拠が無いと成立しない (据え置きの形が無い)"})
        dest = TD / f"{FILES[n].removesuffix('.jsonl')}_evfix_noupdate.jsonl"
        body = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out_rows)
        dest.write_text(body, "utf-8")
        manifest["files"][dest.name] = {"rows": len(out_rows), "sha256": c.sha256_text(body), "not_fixed_dropped": failed}
    (OUT / "manifest_noupdate.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: {"rows": v["rows"], "dropped": len(v["not_fixed_dropped"]), "sha256": v["sha256"]} for k, v in manifest["files"].items()}, ensure_ascii=False, indent=1))
    print(json.dumps(manifest["natural_hold_rates_original"], ensure_ascii=False, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["units", "judge", "rows", "cap-audit", "regen", "write", "noupdate-gen", "noupdate-check", "noupdate-write"])
    a = ap.parse_args()
    with suppress(KeyError):
        pass
    return {"units": cmd_units, "judge": cmd_judge, "rows": cmd_rows, "cap-audit": cmd_cap_audit, "regen": cmd_regen, "write": cmd_write, "noupdate-gen": cmd_noupdate_gen, "noupdate-check": cmd_noupdate_check, "noupdate-write": cmd_noupdate_write}[a.stage]()


if __name__ == "__main__":
    raise SystemExit(main())
