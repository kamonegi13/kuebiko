# ruff: noqa: E501, RUF001, RUF002, RUF003
"""効くところだけの直し (11-13 夜、targeted_fix_brief): 今の状態 (overlay を当てた後) で残る
「繰り返し・定型・水増し」「重い」「対処の欄の契約違反」の指摘と、決定論の契約違反 (対処の欄 3 文以上) だけを、
確かめ (別呼び出し) → 本当の指摘だけ直す → 読み直し → 検査 の順で通し、overlay と教師の元ファイルに反映する。

    .venv/bin/python -m scripts.s26_audit.summary_full.opus4 confirm|fix|reaudit|merge
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

from scripts.s26_audit import common as c
from scripts.s26_audit.run import Budget, StopError, call
from scripts.s26_audit.summary_full import det
from scripts.s26_audit.summary_full.finalize import OVERLAY, _det_set
from scripts.s26_audit.summary_full.opus import (
    AUDIT_RUBRIC,
    EFFORT,
    ITEM,
    LOCK,
    MAX_TOKENS,
    QUESTIONS,
    FixedOutput,
    RowAudit,
    _gather,
    _read,
    _rows,
    audit_inputs,
    material,
    merged_output,
)
from scripts.s26_audit.summary_full.opus2 import FIX2_RUBRIC

KINDS = {"繰り返し・定型・水増し", "対処の欄の契約違反"}
CONFIRM_RUBRIC = """あなたは CTI の要約の教師データ (小さなモデルの学習に使う) の監査の指摘を確かめる審査役です。
別の審査役が出した指摘の一つ一つについて、記事本文と教師の要約 JSON を読み、本当に違反かを独立に判定します。
- 繰り返し・定型・水増し: 同じ文・同じ内容の言い直しが欄の中・欄の間 (summary・analyst_note・remediation) で実際に重なっている、
  どの記事にも当てはまる決まり文句で欄を埋めている、「〜は記載なし」のように無いことを並べている、配列に同じ・ほぼ同じ項目を重ねている、なら違反。
  欄ごとに役割の違う内容 (summary の事実と remediation の具体的な手順) が少し重なるだけなら違反でない
- 対処の欄の契約: 本文に明示された対処だけを 2 文以内で。本文に対処が無ければ null。無いことの説明・対処でない内容・一般論の創作は違反。目安の字数 (120 字) は違反に数えない
- その他の重い指摘: 材料に照らして本当に誤りなら違反
指摘ごとに id をそのまま写し、verdict は「重い違反」「軽い違反」「違反でない」のどれか、reason は 60 字以内。
"""
FIX4_RUBRIC = FIX2_RUBRIC.replace("(2 回目の直し)", "(確かめた指摘だけの直し)").replace("1 回目の直しの結果です", "今の版です").replace("1 回目の直しの読み直し・検査で出た指摘です", "確かめ役が本当の違反と認めた指摘です")


class ConfirmItem(BaseModel):
    id: str
    verdict: Literal["重い違反", "軽い違反", "違反でない"]
    reason: str


class ConfirmVerdict(BaseModel):
    items: list[ConfirmItem]


def _overlay() -> dict[str, dict[str, Any]]:
    return {json.loads(x)["fix"]["row_id_rb3_sirword"]: json.loads(x) for x in OVERLAY.read_text("utf-8").splitlines() if x.strip()}


def current_state() -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """行ごとの今の出力と、今の出力に対する最後の Opus の指摘。"""
    rows, ov = _rows(), _overlay()
    audit = _read("audit.jsonl")
    ra = {1: _read("reaudit.jsonl"), 2: _read("reaudit2.jsonl"), 3: _read("reaudit3.jsonl"), 4: _read("reaudit4.jsonl"), 5: _read("reaudit5.jsonl")}
    outs, finds = {}, {}
    for i, d in rows.items():
        if i in ov:
            outs[i] = json.loads(ov[i]["assistant"])
            r = ra[ov[i]["fix"]["round"]][i]
            if r["fixed_sha"] != det.sha(ov[i]["assistant"]) and i != "train:4261":
                # train:4261 は読み直しの後に URL の括弧だけを半角にした (品質関門の URL 判定のため)
                raise SystemExit(f"読み直しの対象が今の overlay と違う: {i}")
            finds[i] = r["result"]["findings"]
        else:
            outs[i] = json.loads(d["row"]["messages"][-1]["content"])
            finds[i] = audit[i]["result"]["findings"]
    return outs, finds


def targets() -> dict[str, dict[str, Any]]:
    """id → {base, opus: [確かめる指摘], det: [決定論の指摘]}。"""
    outs, finds = current_state()
    out: dict[str, dict[str, Any]] = {}
    for i, o in outs.items():
        fs = [{k: f[k] for k in ("field", "quote", "kind", "severity", "reason")} for f in finds[i] if f["kind"] in KINDS or f["severity"] == "重い"]
        dt = []
        rem = o.get("remediation")
        if isinstance(rem, str) and len(det.sentences(rem)) > 2:
            dt.append({"field": "remediation", "quote": "", "kind": "対処の欄の契約違反", "severity": "軽い", "reason": "remediation が 3 文以上 (契約は 2 文以内)。2 文以内にまとめる"})
        if fs or dt:
            out[i] = {"base": o, "opus": fs, "det": dt}
    return out


async def stage_confirm(budget: Budget, dry: bool) -> None:
    rows, tg = _rows(), targets()
    ids = sorted(i for i, t in tg.items() if t["opus"])
    rubric = f"{CONFIRM_RUBRIC}\n<!-- s26-summary-full-confirm4-v1 -->"
    results = _read("confirm4.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        items = [{"id": f"指摘{n + 1}", **f} for n, f in enumerate(tg[i]["opus"])]
        v = await call("次の指摘それぞれが、材料に照らして本当に違反かを確かめてください。", {**audit_inputs(m, tg[i]["base"]), "指摘": items}, ConfirmVerdict, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=2000, dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "base_sha": det.sha(json.dumps(tg[i]["base"], ensure_ascii=False)), "ok": True, "result": v.model_dump()}

    await _gather(ids, one, results, "confirm4.jsonl", dry)


def confirmed() -> dict[str, list[dict[str, Any]]]:
    tg, cf = targets(), _read("confirm4.jsonl")
    out = {}
    for i, t in tg.items():
        fs = list(t["det"])
        if t["opus"] and cf.get(i, {}).get("ok"):
            verdict = {x["id"]: x["verdict"] for x in cf[i]["result"]["items"]}
            fs += [f for n, f in enumerate(t["opus"]) if verdict.get(f"指摘{n + 1}", "違反でない") != "違反でない"]
        if fs:
            out[i] = fs
    return out


async def stage_fix(budget: Budget, dry: bool) -> None:
    rows, tg, cf = _rows(), targets(), confirmed()
    rubric = f"{FIX4_RUBRIC}\n<!-- s26-summary-full-fix4-v1 -->"
    results = _read("fix4.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        v = await call(QUESTIONS["fix"], {**audit_inputs(m, tg[i]["base"]), "監査役の指摘": cf[i]}, FixedOutput, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["fix"], dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "base_sha": det.sha(json.dumps(tg[i]["base"], ensure_ascii=False)), "ok": True, "result": v.model_dump()}

    await _gather(sorted(cf), one, results, "fix4.jsonl", dry)


async def stage_reaudit(budget: Budget, dry: bool) -> None:
    rows, f4 = _rows(), _read("fix4.jsonl")
    ids = sorted(i for i, r in f4.items() if r.get("ok") and not r["result"]["unfixable"])
    rubric = f"{AUDIT_RUBRIC}\n<!-- s26-summary-full-audit-v1 -->"
    results = _read("reaudit4.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        new = merged_output(m["output"], f4[i]["result"])
        v = await call(QUESTIONS["reaudit"], audit_inputs(m, new), RowAudit, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["reaudit"], dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "fixed_sha": det.sha(json.dumps(new, ensure_ascii=False)), "ok": True, "result": v.model_dump()}

    await _gather(ids, one, results, "reaudit4.jsonl", dry)


def _bad(fs: list[dict[str, Any]]) -> int:
    return sum(1 for f in fs if f["kind"] in KINDS or f["severity"] == "重い")


def merge() -> None:
    """通った行だけ overlay を差し替える/足す。条件: 重い 0・確かめた型の指摘が減る・全指摘が増えない・
    決定論/機械検査が元 (rb3 の出力) より増えない・決定論の対処 3 文以上が 0。"""
    sys.path.insert(0, str(det.UNTRANS_WT))
    from src.cti.translation_untranslated import find_untranslated

    sys.path.insert(0, str(c.ROOT / "data/mlx/s24_teacher"))
    from summary_common import mechanical_problems  # type: ignore[import-not-found]

    rows, ov, tg, cf = _rows(), _overlay(), targets(), confirmed()
    _, finds = current_state()
    f4, r4 = _read("fix4.jsonl"), _read("reaudit4.jsonl")
    result: dict[str, str] = {}
    for i in sorted(cf):
        f = f4.get(i)
        if not f or not f.get("ok") or f["base_sha"] != det.sha(json.dumps(tg[i]["base"], ensure_ascii=False)):
            result[i] = "直しが無い/土台が違う"
            continue
        if f["result"]["unfixable"]:
            result[i] = "直せない: " + f["result"]["unfixable_reason"][:100]
            continue
        m = material(rows[i]["row"])
        old = m["output"]
        new = merged_output(old, f["result"])
        ra = r4.get(i)
        if not ra or not ra.get("ok") or ra["fixed_sha"] != det.sha(json.dumps(new, ensure_ascii=False)):
            result[i] = "読み直しが無い"
            continue
        fs = ra["result"]["findings"]
        reasons = []
        if any(x["severity"] == "重い" for x in fs):
            reasons.append("重い指摘")
        if _bad(fs) >= max(1, _bad(finds[i])) and not tg[i]["det"]:
            reasons.append("確かめた型の指摘が減らない")
        if len(fs) > len(finds[i]):
            reasons.append("指摘が増えた")
        if _det_set(new, m, find_untranslated) - _det_set(old, m, find_untranslated) or set(mechanical_problems(new, m["title"], m["body"])) - set(mechanical_problems(old, m["title"], m["body"])):
            reasons.append("検査が増えた")
        rem = new.get("remediation")
        if isinstance(rem, str) and len(det.sentences(rem)) > 2:
            reasons.append("対処が 3 文以上のまま")
        if reasons:
            result[i] = " / ".join(reasons)
            continue
        asst = rows[i]["row"]["messages"][-1]["content"]
        changed = [k for k in old if old[k] != new[k]]
        prev = ov.get(i)
        ov[i] = {
            "key": det.sha(rows[i]["row"]["messages"][0]["content"]),
            "old_assistant_sha256": det.sha(asst),
            "assistant": json.dumps(new, ensure_ascii=False),
            "old_fields": {k: old[k] for k in changed},
            "fix": {**(prev["fix"] if prev else {"kind": sorted({x["kind"] for x in cf[i]}), "fixed_by": f"{c.JUDGE} (medium)", "row_id_rb3_sirword": i, "origin": rows[i]["row"]["meta"].get("origin")}),
                    "round": 4, "changed_fields": changed, "fixed_at": datetime.now(UTC).date().isoformat()},
        }
        result[i] = "採用"
    OVERLAY.write_text("".join(json.dumps(ov[k], ensure_ascii=False) + "\n" for k in sorted(ov)), "utf-8")
    (det.OUT / "round4_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    from collections import Counter

    print(Counter(v if v == "採用" else v.split(":")[0] for v in result.values()))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["targets", "confirm", "fix", "reaudit", "merge", "round5", "merge5"])
    ap.add_argument("--budget", type=int, default=200)
    args = ap.parse_args()
    if args.stage == "targets":
        tg = targets()
        print("対象", len(tg), "Opus で確かめる", sum(bool(t["opus"]) for t in tg.values()), "決定論", sum(bool(t["det"]) for t in tg.values()),
              "指摘", sum(len(t["opus"]) for t in tg.values()), "重い", sum(f["severity"] == "重い" for t in tg.values() for f in t["opus"]))
        return 0
    if args.stage == "merge":
        merge()
        return 0
    if args.stage == "merge5":
        merge5()
        return 0
    budget = Budget(args.stage, args.budget)
    sys.path.insert(0, str(c.ROOT))
    from scripts.replay._lock import adjudication_lock

    code = 0
    fn = {"confirm": stage_confirm, "fix": stage_fix, "reaudit": stage_reaudit, "round5": stage_round5}[args.stage]
    with adjudication_lock(LOCK.with_suffix(f".{args.stage}4.lock"), owner=f"{ITEM}:{args.stage}4"):
        try:
            asyncio.run(fn(budget, False))
        except StopError as exc:
            print("止めた:", exc)
            code = 2
        finally:
            row = {"time": datetime.now(UTC).isoformat(), "item": ITEM, "stage": f"{args.stage}4", "judge": c.JUDGE, "effort": EFFORT, "rubric": f"s26-summary-full-{args.stage}4-v1",
                   "opus_calls_charged": budget.used, "budget_limit": budget.limit, "cache_hits": budget.hits, "n_failed": budget.failed, "refused": budget.refused}
            print(json.dumps(row, ensure_ascii=False))
            c.append_jsonl(c.LEDGER, [row])
            c.append_jsonl(det.OUT / "opus_ledger.jsonl", [row])
    return code




# ---------------------------------------------------------------- 5 回目 (4 回目で通らなかった行を、4 回目の直しを土台に 1 回だけ)


def round5_targets() -> dict[str, dict[str, Any]]:
    res = json.loads((det.OUT / "round4_result.json").read_text("utf-8"))
    rows, f4, r4 = _rows(), _read("fix4.jsonl"), _read("reaudit4.jsonl")
    out = {}
    for i, v in res.items():
        if v == "採用" or i not in r4 or not r4[i].get("ok"):
            continue
        base = merged_output(material(rows[i]["row"])["output"], f4[i]["result"])
        fs = [{k: f[k] for k in ("field", "quote", "kind", "severity", "reason")} for f in r4[i]["result"]["findings"] if f["kind"] in KINDS or f["severity"] == "重い"]
        if fs:
            out[i] = {"base": base, "opus": fs}
    return out


async def stage_round5(budget: Budget, dry: bool) -> None:
    rows, tg = _rows(), round5_targets()
    crub = f"{CONFIRM_RUBRIC}\n<!-- s26-summary-full-confirm5-v1 -->"
    frub = f"{FIX4_RUBRIC}\n<!-- s26-summary-full-fix5-v1 -->"
    arub = f"{AUDIT_RUBRIC}\n<!-- s26-summary-full-audit-v1 -->"
    results = _read("round5.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        base = tg[i]["base"]
        items = [{"id": f"指摘{n + 1}", **f} for n, f in enumerate(tg[i]["opus"])]
        cv = await call("次の指摘それぞれが、材料に照らして本当に違反かを確かめてください。", {**audit_inputs(m, base), "指摘": items}, ConfirmVerdict, rubric=crub, effort=EFFORT, budget=budget, max_tokens=2000, dry=dry)
        if cv is None:
            return None
        verdict = {x.id: x.verdict for x in cv.items}
        fs = [f for n, f in enumerate(tg[i]["opus"]) if verdict.get(f"指摘{n + 1}", "違反でない") != "違反でない"]
        rec: dict[str, Any] = {"id": i, "base_sha": det.sha(json.dumps(base, ensure_ascii=False)), "confirmed": len(fs), "asked": len(items)}
        if not fs:
            return {**rec, "fixed": None, "reaudit": None}
        fx = await call(QUESTIONS["fix"], {**audit_inputs(m, base), "監査役の指摘": fs}, FixedOutput, rubric=frub, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["fix"], dry=dry)
        if fx is None or fx.unfixable:
            return {**rec, "fixed": None, "reaudit": None, "unfixable": bool(fx and fx.unfixable)}
        new = merged_output(m["output"], fx.model_dump())
        ra = await call(QUESTIONS["reaudit"], audit_inputs(m, new), RowAudit, rubric=arub, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["reaudit"], dry=dry)
        return {**rec, "fixed": new, "reaudit": ra.model_dump() if ra else None}

    await _gather(sorted(tg), one, results, "round5.jsonl", dry)


def merge5() -> None:
    sys.path.insert(0, str(det.UNTRANS_WT))
    from src.cti.translation_untranslated import find_untranslated

    sys.path.insert(0, str(c.ROOT / "data/mlx/s24_teacher"))
    from summary_common import mechanical_problems  # type: ignore[import-not-found]

    bk = {json.loads(x)["fix"]["row_id_rb3_sirword"]: json.loads(x) for x in (OVERLAY.parent / (OVERLAY.name + ".bak_round3_20261113")).read_text("utf-8").splitlines() if x.strip()}
    audit, ra3 = _read("audit.jsonl"), {1: _read("reaudit.jsonl"), 2: _read("reaudit2.jsonl"), 3: _read("reaudit3.jsonl")}

    def finds3(i: str) -> list[dict[str, Any]]:
        return ra3[bk[i]["fix"]["round"]][i]["result"]["findings"] if i in bk else audit[i]["result"]["findings"]

    rows, ov, r5 = _rows(), _overlay(), _read("round5.jsonl")
    result = json.loads((det.OUT / "round4_result.json").read_text("utf-8"))
    for i, r in r5.items():
        if r.get("fixed") is None or r.get("reaudit") is None:
            result[i] = "5 回目: 確かめで違反なし/直せない → 3 回目までの版のまま" if r.get("confirmed") == 0 else "5 回目: 直し・読み直しなし → 3 回目までの版のまま"
            continue
        m = material(rows[i]["row"])
        old, new, fs = m["output"], r["fixed"], r["reaudit"]["findings"]
        reasons = []
        if any(x["severity"] == "重い" for x in fs):
            reasons.append("重い指摘")
        if _bad(fs) >= max(1, _bad(finds3(i))):
            reasons.append("確かめた型の指摘が減らない")
        if len(fs) > len(finds3(i)):
            reasons.append("指摘が増えた")
        if _det_set(new, m, find_untranslated) - _det_set(old, m, find_untranslated) or set(mechanical_problems(new, m["title"], m["body"])) - set(mechanical_problems(old, m["title"], m["body"])):
            reasons.append("検査が増えた")
        rem = new.get("remediation")
        if isinstance(rem, str) and len(det.sentences(rem)) > 2:
            reasons.append("対処が 3 文以上のまま")
        if reasons:
            result[i] = "5 回目も不合格 (" + " / ".join(reasons) + ") → 3 回目までの版のまま"
            continue
        changed = [k for k in old if old[k] != new[k]]
        prev = ov.get(i)
        ov[i] = {
            "key": det.sha(rows[i]["row"]["messages"][0]["content"]),
            "old_assistant_sha256": det.sha(rows[i]["row"]["messages"][-1]["content"]),
            "assistant": json.dumps(new, ensure_ascii=False),
            "old_fields": {k: old[k] for k in changed},
            "fix": {**(prev["fix"] if prev else {"kind": ["確かめた指摘"], "fixed_by": f"{c.JUDGE} (medium)", "row_id_rb3_sirword": i, "origin": rows[i]["row"]["meta"].get("origin")}),
                    "round": 5, "changed_fields": changed, "fixed_at": datetime.now(UTC).date().isoformat()},
        }
        result[i] = "採用 (5 回目)"
    OVERLAY.write_text("".join(json.dumps(ov[k], ensure_ascii=False) + "\n" for k in sorted(ov)), "utf-8")
    (det.OUT / "round45_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    from collections import Counter

    print(Counter(v.split(" (")[0].split(":")[0] if not v.startswith("5 回目も") else "5 回目も不合格" for v in result.values()))


if __name__ == "__main__":
    raise SystemExit(main())
