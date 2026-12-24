# ruff: noqa: E501
"""S26-INHERITED-AUDIT: 継承教師・低標本率タスクの追加監査 (S26-TEACHER-AUDIT の物差しを流用)。

    python -m scripts.s26_audit.inherited design      # plan.json と items.jsonl を凍結 (Opus を呼ぶ前、1 回だけ)
    python -m scripts.s26_audit.inherited pair        # pair 全 71 行を 2 回独立に盲検判定 (現行の事象の定義)
    python -m scripts.s26_audit.inherited sample      # 標本の監査 (kind / summary 継承 / 5 タスク)
    python -m scripts.s26_audit.inherited confirm     # 重い指摘の確認
    python -m scripts.s26_audit.inherited aggregate   # 率・区間・全数に広げる task を決める (summary.json)
    python -m scripts.s26_audit.inherited expand      # 全数監査 (plan の優先順・予算の範囲)
    python -m scripts.s26_audit.inherited relabel     # 誤りの行の付け直し (2 回一致のみ)

ロック data/eval/adjudication.lock は 30 件ごとに取り直す (取れなければ待って再試行)。
出力は件数・率・id だけ (本文・教師の出力は書かない)。dataset は変更しない。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from scripts.replay._lock import AdjudicationLockBusyError, adjudication_lock
from scripts.s26_audit import common as c
from scripts.s26_audit.aggregate import wilson
from scripts.s26_audit.run import Budget, StopError, call

ITEM = "S26-INHERITED-AUDIT"
OWN_LOCK = c.ROOT / "data" / "eval" / "adjudication_s26_inherited.lock"
OUT = c.ROOT / "data" / "eval" / "s26_inherited_audit"
DEF_DOC = c.ROOT / "docs" / "event_identity_definition.md"
SEED = 20261111
SEED_RELABEL = 20261113
LINE = 0.10
CHUNK = 30
LOCK_WAIT_SECONDS = 10800
LOCK_RETRY_SECONDS = 1
CONCURRENCY = 3

KIND_N, SUMMARY_N, OTHER_N = 100, 80, 40
OTHER_TASKS = ("triage", "pir", "axes", "judgment", "pir_focus")
STAGE_LIMITS = {"pair": 150, "sample": 400, "confirm": 100, "expand": 250}
# 11-12 調整役の指示で +380 回 (axes の全数監査、plan.json の規則どおり)。plan.json は凍結のまま、定数だけ引き上げる
TOTAL_CAP = 1076
RELABEL_RESERVE = 30
EXPAND_LIMIT = 300

PAIR_RUBRIC_ID = "s26-inherited-pair-v1"
RELABEL_RUBRIC_ID = "s26-inherited-relabel-v1"


class PairVerdict(BaseModel):
    verdict: Literal["同じ事象", "別の事象"]
    relation: Literal["同じ事案の報道 (続報・別媒体・別言語を含む)", "修正と悪用", "派生 (指導・処分・声明)", "同じ行為者の別の作戦", "まとめ・一括の勧告との包含", "別の被害者・別の事案", "その他"]
    boundary: bool
    reason: str


class RelabelOut(BaseModel):
    output: str


def _definition_text() -> str:
    text = DEF_DOC.read_text("utf-8")
    a, b = text.index("## 1. 定義"), text.index("### 用途ごとに束ねる範囲")
    return text[a:b].strip()


def pair_rubric() -> str:
    return (
        "あなたは CTI の学習データを監査する審査役です。2 本の記事 (記事 A・記事 B) が、下の「同じ事象」の定義に照らして"
        "同じ事象かを判定します。記事の組だけが材料です (別の判定は見せていません)。\n"
        "- 同じ事象 = 定義の「同じ事象」「同じ事象 (続報)」の行。第 n 報・別媒体・別言語の報道は同じ事象\n"
        "- 別の事象 = 修正 ⇔ 悪用、派生、同じ行為者の別の作戦、まとめとの包含、別の被害者など。定義が系統・包含で結ぶとするものは「別の事象」\n"
        "- relation: 判定の根拠の型を 1 つ。boundary: 定義からどちらとも言えるとき true (その場合も verdict は必ず 1 つ選ぶ)\n"
        "- reason: 「両記事とも…」の形で 1〜2 文、150 字以内。判定の根拠 (行為者・行為・対象の一致/不一致) だけを書く\n\n"
        "# 「同じ事象」の定義 (docs/event_identity_definition.md §1、2026-10-22 利用者判断)\n\n"
        + _definition_text()
    )


RELABEL_RUBRIC = (
    "あなたは CTI の学習データの正解を作る役です。入力 (指示と材料) だけを材料に、指示が求める出力を作ります。"
    "出力は指示どおりの JSON の文字列 1 つで、それ以外は書かない (コードフェンス・前置き無し)。"
    "指示の判定基準・出力の形・欄の名前を厳守し、材料に無い事実を書かない。"
)


# ---------------------------------------------------------------- 設計


def _is_inherited_kind(r: dict[str, Any]) -> bool:
    return str(r["meta"].get("teacher", "")).startswith("dataset_s22 から継承")


def _is_inherited_summary(r: dict[str, Any]) -> bool:
    return r["meta"].get("origin") == "original" and str(r["meta"].get("teacher", "")).startswith("s22-inherited")


def _label(task: str, row: dict[str, Any]) -> str:
    try:
        o = json.loads(row["messages"][-1]["content"])
    except json.JSONDecodeError:
        return "?"
    key = {"kind": "kind", "triage": "importance", "pir": "matched", "axes": "scope", "judgment": "article_type", "summary": "importance"}.get(task)
    return str(o.get(key)) if key else "all"


def row_key(row: dict[str, Any]) -> str:
    """取り込み・付け替えの鍵。meta.input_sha があればそれ、無ければ (pair) 入力 (system+user) の sha256。"""
    sha = row.get("meta", {}).get("input_sha")
    if sha:
        return str(sha)
    return c.sha256_text(json.dumps(row["messages"][:-1], ensure_ascii=False, sort_keys=True))


def _alloc(pool: list[dict[str, Any]], n: int, rng: random.Random) -> list[dict[str, Any]]:
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in pool:
        by[r["stratum"]].append(r)
    n = min(n, len(pool))
    q = {s: n * len(v) / len(pool) for s, v in by.items()}
    k = {s: int(x) for s, x in q.items()}
    for s in sorted(q, key=lambda s: (-(q[s] - k[s]), s))[: n - sum(k.values())]:
        k[s] += 1
    out: list[dict[str, Any]] = []
    for s in sorted(by):
        p = sorted(by[s], key=lambda r: r["id"])
        rng.shuffle(p)
        out.extend(p[: k[s]])
    return out


def _populations() -> dict[str, list[dict[str, Any]]]:
    pops: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in c.load_dataset():
        t, r = d["task"], d["row"]
        if t == "kind" and not _is_inherited_kind(r):
            continue
        if t == "summary" and not _is_inherited_summary(r):
            continue
        if t not in ("pair", "kind", "summary", *OTHER_TASKS):
            continue
        pops[t].append({"id": f"{d['split']}:{d['line']}", "task": t, "stratum": _label(t, r), "row_sha": c.row_sha(r), "key": row_key(r)})
    return pops


def cmd_design() -> int:
    if (OUT / "plan.json").exists():
        raise SystemExit("plan.json は凍結済み。書き直さない")
    pops = _populations()
    rng = random.Random(SEED)
    items: list[dict[str, Any]] = [{**r, "phase": "pair"} for r in sorted(pops["pair"], key=lambda r: r["id"])]
    alloc = {"kind": KIND_N, "summary": SUMMARY_N, **{t: OTHER_N for t in OTHER_TASKS}}
    for t, n in alloc.items():
        items.extend({**r, "phase": "sample"} for r in _alloc(pops[t], n, rng))
    items_text = "".join(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n" for i in items)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "items.jsonl").write_text(items_text, "utf-8")
    rubric_pair = pair_rubric()
    files = {str(p.relative_to(c.ROOT)): c.sha256_file(p) for p in (c.DATASET_DIR / "train.jsonl", c.DATASET_DIR / "valid.jsonl", DEF_DOC, c.RUBRIC_V8R7)}
    plan = {
        "item": ITEM,
        "fixed_at": datetime.now(UTC).isoformat(),
        "prereg": "n/a: 教師の監査 (判定ではない)。S26-TEACHER-AUDIT (scripts/s26_audit) の物差し・盲検の入力の作り方を流用",
        "judge": c.JUDGE,
        "effort": {"summary": c.EFFORT_SUMMARY, "other_kind_and_single_article_tasks": c.EFFORT_OTHER, "pair": c.EFFORT_OTHER, "confirm": c.EFFORT_OTHER, "relabel": c.EFFORT_OTHER},
        "seeds": {"sample": SEED, "relabel": SEED_RELABEL},
        "pass_line": {"what": "task の誤ラベル率 (確認された重い違反が 1 件以上ある行の割合) の Wilson 95% 区間の上限", "op": "<=", "line": LINE},
        "dataset_files_sha256": files,
        "populations": {t: len(v) for t, v in pops.items()},
        "sample": {
            "pair": "全 71 行 (全数)、2 回独立の盲検判定 (札 -r1 / -r2)。審査役には記事の組だけを渡す (教師の判定・旧プロンプトは見せない)。現行の定義 = docs/event_identity_definition.md §1",
            "kind": f"継承 (meta.teacher が dataset_s22 から継承) {len(pops['kind'])} 行から {KIND_N} (教師の kind 値で層化・比例配分・最大剰余)",
            "summary": f"s22 継承 (origin=original) {len(pops['summary'])} 行から {SUMMARY_N} (教師の importance で層化・比例)",
            "others": {t: f"{len(pops[t])} 行から {OTHER_N} (triage=importance / pir=matched / axes=scope / judgment=article_type で層化・比例、pir_focus は無層)" for t in OTHER_TASKS},
            "items_jsonl_sha256": c.sha256_text(items_text),
            "n_items": len(items),
        },
        "error_definition": "行の誤り = 1 回目の監査の重い指摘のうち、確認の段で「重い違反」と確かめられたものが 1 件以上ある行。確認の上限で確かめられなかった重い指摘は重いに数える (保守側)。pair は 2 回の判定が一致して教師の same_event と食い違う行。summary は内容 (importance 以外) の重い違反で数え、importance の盲検一致は参考で別に出す (継承行の importance は v8r7 の付け直し表で既に Opus 付け直し済み)。",
        "expansion_rule": f"標本の Wilson 上限が {LINE:.0%} を超える task は残りの行へ全数監査を広げる (n=40 では 1 件の誤りで超える)。広げる順は残りの行が少ない task から、task の全部 (確認込みの見積り = 残り行数 × 1.25) が expand の予算 {STAGE_LIMITS['expand']} から付け直しの予備 {RELABEL_RESERVE} を引いた残りに入るときだけ着手し、入らなければ止めて報告 (部分の全数は作らない)。",
        "relabel_rule": "pair: 2 回の判定が一致 (verdict 同じ) かつ教師の same_event と食い違う行だけ、定義に従うラベルへ付け替える (reason は 1 回目の文)。一致しない・boundary が 2 回とも true でも一致なら付け替え、割れたら外す。"
        " 他の task の誤りの行: 入力だけを渡して Opus が出力を 2 回独立に作り直し、ラベルの欄 (kind=kind / triage=importance / pir=matched / axes=全 12 欄 / judgment=ラベルの欄全部 (rationale 系の自由文を除く)) が 2 回一致し、かつ作り直した出力が再監査 (同じ物差し) で重い指摘 0 件なら付け替え (出力は 1 回目)。"
        " 一致しない・再監査が通らない・自由文だけの task (summary / pir_focus。付け直しは 1 回目の作り直しが再監査を通り、2 回目と分類欄が一致するときのみ) で通らない行は外す。外すのは直しても通らない行だけ。",
        "stage_limits": STAGE_LIMITS,
        "opus_budget": {"total_cap": TOTAL_CAP, "ledger": "data/eval/adjudication_ledger.jsonl (段ごとに追記)"},
        "rubrics": {PAIR_RUBRIC_ID: {"sha256": c.sha256_text(rubric_pair)}, "other": c.sha256_text(c.OTHER_RUBRIC), "summary": c.sha256_text(c.summary_rubric(c.load_importance_section())), "confirm": c.sha256_text(c.CONFIRM_RUBRIC), "relabel": c.sha256_text(RELABEL_RUBRIC)},
        "rubric_texts": {PAIR_RUBRIC_ID: rubric_pair, RELABEL_RUBRIC_ID: RELABEL_RUBRIC},
        "limitation": "継承行の教師は行ごとの記録が無く、教師の判定を見ない盲検でも審査役 (Opus 5.5) と付け直し役が同じモデルなので、モデル固有の癖は見えない。pair は定義の文だけが基準で、定義に当たらない境界の型は boundary として残る。",
    }
    plan["plan_sha256"] = c.sha256_text(json.dumps(plan, ensure_ascii=False, sort_keys=True))
    (OUT / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), "utf-8")
    print("凍結", len(items), Counter(i["task"] + ":" + i["phase"] for i in items))
    return 0


# ---------------------------------------------------------------- 実行の共通部品


def _plan() -> dict[str, Any]:
    p = json.loads((OUT / "plan.json").read_text("utf-8"))
    for rel, sha in p["dataset_files_sha256"].items():
        if c.sha256_file(c.ROOT / rel) != sha:
            raise SystemExit(f"凍結後にファイルが変わった: {rel}")
    if c.sha256_text(pair_rubric()) != p["rubrics"][PAIR_RUBRIC_ID]["sha256"]:
        raise SystemExit("pair の物差しが凍結と違う")
    return p


def _items() -> list[dict[str, Any]]:
    p = json.loads((OUT / "plan.json").read_text("utf-8"))
    items = c.read_jsonl(OUT / "items.jsonl")
    if c.sha256_text("".join(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n" for i in items)) != p["sample"]["items_jsonl_sha256"]:
        raise SystemExit("items.jsonl が凍結と違う")
    return items


def _rows() -> dict[str, dict[str, Any]]:
    return {f"{d['split']}:{d['line']}": d for d in c.load_dataset()}


def _load(name: str) -> dict[str, dict[str, Any]]:
    path = OUT / name
    return {r["id"]: r for r in c.read_jsonl(path)} if path.exists() else {}


def _save(name: str, rows: dict[str, dict[str, Any]]) -> None:
    (OUT / name).write_text("".join(json.dumps(rows[k], ensure_ascii=False) + "\n" for k in sorted(rows)), "utf-8")


def _ledger(stage: str, budget: Budget, effort: str, rubric: str) -> None:
    row = {"time": datetime.now(UTC).isoformat(), "item": ITEM, "stage": stage, "judge": c.JUDGE, "effort": effort, "rubric": rubric,
           "opus_calls_charged": budget.used, "budget_limit": budget.limit, "cache_hits": budget.hits, "n_failed": budget.failed, "refused": budget.refused}
    print(json.dumps(row, ensure_ascii=False))
    c.append_jsonl(c.LEDGER, [row])
    c.append_jsonl(OUT / "opus_ledger.jsonl", [row])


def _used_total() -> int:
    p = OUT / "opus_ledger.jsonl"
    return sum(r["opus_calls_charged"] for r in c.read_jsonl(p)) if p.exists() else 0


def _chunks(seq: list[Any]) -> list[list[Any]]:
    return [seq[i : i + CHUNK] for i in range(0, len(seq), CHUNK)]


def _run_chunks(stage: str, owner: str, work: list[Any], fn: Any, budget: Budget) -> int:
    """work を CHUNK 件ずつ、ロックを取って fn(chunk) を asyncio で回す。上限で止まれば 2。"""
    for ch in _chunks(work):
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                with adjudication_lock(OWN_LOCK, owner=f"{ITEM}:{owner}"):
                    asyncio.run(fn(ch))
                break
            except AdjudicationLockBusyError:
                if time.monotonic() > deadline:
                    print("ロックが取れない (待ち切れ)")
                    return 75
                time.sleep(LOCK_RETRY_SECONDS)
            except StopError as exc:
                print("止めた:", exc)
                return 2
    return 0


# ---------------------------------------------------------------- pair


async def _pair_round(items: list[dict[str, Any]], rnd: int, budget: Budget, rows: dict[str, dict[str, Any]], store: dict[str, dict[str, Any]]) -> None:
    sem = asyncio.Semaphore(CONCURRENCY)
    rubric = f"{pair_rubric()}\n<!-- {PAIR_RUBRIC_ID}-r{rnd} -->"
    q = "次の記事の組が、定義に照らして同じ事象かを判定してください。" + ("" if rnd == 1 else " (独立の 2 回目の判定)")

    async def one(it: dict[str, Any]) -> None:
        user = next(m["content"] for m in rows[it["id"]]["row"]["messages"] if m["role"] == "user")
        async with sem:
            v = await call(q, {"記事の組": user}, PairVerdict, rubric=rubric, effort=c.EFFORT_OTHER, budget=budget, max_tokens=1500, dry=False)
        store[it["id"]] = {"id": it["id"], "round": rnd, "ok": v is not None, "result": v.model_dump() if v else None}

    await asyncio.gather(*[one(i) for i in items])


def cmd_pair() -> int:
    plan = _plan()
    items = [i for i in _items() if i["phase"] == "pair"]
    rows = _rows()
    budget = Budget("pair", plan["stage_limits"]["pair"])
    code = 0
    stores = {1: _load("pair_r1.jsonl"), 2: _load("pair_r2.jsonl")}
    try:
        for rnd in (1, 2):
            todo = [i for i in items if not stores[rnd].get(i["id"], {}).get("ok")]
            code = _run_chunks("pair", f"pair-r{rnd}", todo, lambda ch, rnd=rnd: _pair_round(ch, rnd, budget, rows, stores[rnd]), budget)
            _save(f"pair_r{rnd}.jsonl", stores[rnd])
            if code:
                break
    finally:
        _ledger("pair", budget, c.EFFORT_OTHER, PAIR_RUBRIC_ID)
    return code


# ---------------------------------------------------------------- 標本の監査・確認 (S26-TEACHER-AUDIT と同じ)


def _inputs(it: dict[str, Any], d: dict[str, Any]) -> dict[str, Any]:
    if c.row_sha(d["row"]) != it["row_sha"]:
        raise SystemExit(f"行の sha が凍結と違う: {it['id']}")
    if it["task"] == "summary":
        m = c.summary_material(d["row"])
        return {"見出し": m["title"], "配信元": m["feed"], "記事本文": m["body"], "教師の要約 JSON (importance を外した)": m["output"]}
    m = c.other_material(d["row"])
    return {"課題": it["task"], "入力": m["input"], "教師の出力": m["output"]}


def _audit_spec(task: str) -> tuple[str, type[BaseModel], str, str, str]:
    if task == "summary":
        return c.summary_rubric(c.load_importance_section()) + f"\n<!-- {c.SUMMARY_RUBRIC_ID} -->", c.SummaryAudit, c.EFFORT_SUMMARY, c.QUESTIONS[("summary", 1)], "summary"
    return c.OTHER_RUBRIC + f"\n<!-- {c.OTHER_RUBRIC_ID} -->", c.OtherAudit, c.EFFORT_OTHER, c.QUESTIONS[("other", 1)], "other"


async def _audit_chunk(items: list[dict[str, Any]], budget: Budget, rows: dict[str, dict[str, Any]], store: dict[str, dict[str, Any]]) -> None:
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(it: dict[str, Any]) -> None:
        rubric, schema, effort, q, kind = _audit_spec(it["task"])
        async with sem:
            v = await call(q, _inputs(it, rows[it["id"]]), schema, rubric=rubric, effort=effort, budget=budget, max_tokens=c_max(kind), dry=False)
        store[it["id"]] = {"id": it["id"], "task": it["task"], "stratum": it["stratum"], "ok": v is not None, "result": v.model_dump() if v else None}

    await asyncio.gather(*[one(i) for i in items])


def c_max(kind: str) -> int:
    return 4000 if kind == "summary" else 3000


def _audit_items(items: list[dict[str, Any]], stage: str, limit: int, name: str) -> int:
    rows = _rows()
    store = _load(name)
    budget = Budget(stage, limit)
    code = 0
    try:
        # effort を揃えるため summary (high) → 他 (medium) の順 (環境変数 CLAUDECODE_EFFORT の競合を避ける)
        for group in ("summary", "other"):
            todo = [i for i in items if (i["task"] == "summary") == (group == "summary") and not store.get(i["id"], {}).get("ok")]
            code = _run_chunks(stage, f"{stage}-{group}", todo, lambda ch: _audit_chunk(ch, budget, rows, store), budget)
            _save(name, store)
            if code:
                break
    finally:
        _save(name, store)
        _ledger(stage, budget, "summary=high/other=medium", "s26-teacher-audit-{summary,other}-v1")
    return code


def cmd_sample() -> int:
    plan = _plan()
    items = [i for i in _items() if i["phase"] == "sample"]
    return _audit_items(items, "sample", plan["stage_limits"]["sample"], "audit.jsonl")


async def _confirm_chunk(targets: list[dict[str, Any]], budget: Budget, rows: dict[str, dict[str, Any]], items: dict[str, dict[str, Any]], store: dict[str, dict[str, Any]]) -> None:
    sem = asyncio.Semaphore(CONCURRENCY)
    rubric = f"{c.CONFIRM_RUBRIC}\n<!-- {c.CONFIRM_RUBRIC_ID} -->"

    async def one(r: dict[str, Any]) -> None:
        heavy = [f for f in r["result"]["findings"] if f["severity"] == "重い"]
        findings = [{"id": f"指摘{n + 1}", "kind": f["kind"], "quote": f["quote"], "reason": f["reason"]} for n, f in enumerate(heavy)]
        inputs = {**_inputs(items[r["id"]], rows[r["id"]]), "指摘": findings}
        async with sem:
            v = await call(c.QUESTIONS[("confirm", 1)], inputs, c.ConfirmVerdict, rubric=rubric, effort=c.EFFORT_OTHER, budget=budget, max_tokens=2000, dry=False)
        store[r["id"]] = {"id": r["id"], "n_heavy": len(heavy), "ok": v is not None, "result": v.model_dump() if v else None}

    await asyncio.gather(*[one(r) for r in targets])


def cmd_confirm(stage: str = "confirm") -> int:
    plan = _plan()
    items = {i["id"]: i for i in _items()}
    items.update({i["id"]: i for i in c.read_jsonl(OUT / "items_expand.jsonl")} if (OUT / "items_expand.jsonl").exists() else {})
    audit = {**_load("audit.jsonl"), **_load("audit_expand.jsonl")}
    store = _load("confirm.jsonl")
    todo = sorted((r for r in audit.values() if r["ok"] and any(f["severity"] == "重い" for f in r["result"]["findings"]) and not store.get(r["id"], {}).get("ok")), key=lambda r: r["id"])
    rows = _rows()
    budget = Budget("confirm", plan["stage_limits"]["confirm"] if stage == "confirm" else EXPAND_LIMIT)
    code = 0
    try:
        code = _run_chunks("confirm", "confirm", todo, lambda ch: _confirm_chunk(ch, budget, rows, items, store), budget)
    finally:
        _save("confirm.jsonl", store)
        _ledger("confirm", budget, c.EFFORT_OTHER, c.CONFIRM_RUBRIC_ID)
    print("確認の対象", len(todo))
    return code


# ---------------------------------------------------------------- 集計


def row_errors() -> dict[str, dict[str, Any]]:
    """行ごとの誤り判定 (標本・全数の監査 + 確認)。"""
    audit = {**_load("audit.jsonl"), **_load("audit_expand.jsonl")}
    confirm = _load("confirm.jsonl")
    out: dict[str, dict[str, Any]] = {}
    for rid, r in audit.items():
        if not r["ok"]:
            out[rid] = {"task": r["task"], "failed": True, "heavy": False, "kinds": []}
            continue
        heavy = [f for f in r["result"]["findings"] if f["severity"] == "重い"]
        cf = confirm.get(rid)
        confirmed: list[str] = []
        for n, f in enumerate(heavy):
            v = None
            if cf and cf["ok"]:
                v = next((x["verdict"] for x in cf["result"]["items"] if x["id"] == f"指摘{n + 1}"), None)
            if v is None or v == "重い違反":  # 確かめられなかったものは重いに数える
                confirmed.append(f["kind"])
        out[rid] = {"task": r["task"], "failed": False, "heavy": bool(confirmed), "kinds": confirmed, "unconfirmed": bool(heavy) and not (cf and cf["ok"])}
    return out


def pair_result() -> dict[str, Any]:
    items = [i for i in _items() if i["phase"] == "pair"]
    rows = _rows()
    r1, r2 = _load("pair_r1.jsonl"), _load("pair_r2.jsonl")
    per: dict[str, dict[str, Any]] = {}
    for it in items:
        a, b = r1.get(it["id"]), r2.get(it["id"])
        teacher = json.loads(rows[it["id"]]["row"]["messages"][-1]["content"])["same_event"]
        if not (a and b and a["ok"] and b["ok"]):
            per[it["id"]] = {"status": "judge_failed", "teacher": teacher}
            continue
        va, vb = a["result"]["verdict"] == "同じ事象", b["result"]["verdict"] == "同じ事象"
        if va != vb:
            per[it["id"]] = {"status": "split", "teacher": teacher}
        elif va == teacher:
            per[it["id"]] = {"status": "agree_teacher", "teacher": teacher, "boundary": a["result"]["boundary"] and b["result"]["boundary"]}
        else:
            per[it["id"]] = {"status": "relabel", "teacher": teacher, "new": va, "relation": a["result"]["relation"]}
    return per


def cmd_aggregate() -> int:
    plan = _plan()
    errs = row_errors()
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rid, e in errs.items():
        by[e["task"]].append({"id": rid, **e})
    pops = plan["populations"]
    tasks: dict[str, Any] = {}
    for t, v in sorted(by.items()):
        n = sum(1 for x in v if not x["failed"])
        k = sum(1 for x in v if x["heavy"])
        ci = wilson(k, n)
        tasks[t] = {"population": pops[t], "audited": n, "failed": len(v) - n, "error_rows": k, "rate": round(k / n, 4) if n else None, "wilson95": ci, "upper_over_line": bool(ci and ci[1] > LINE),
                    "kinds": dict(Counter(kk for x in v for kk in x["kinds"])), "unconfirmed_rows": sum(1 for x in v if x.get("unconfirmed")), "full_audit": n == pops[t]}
    pr = pair_result()
    summ = {"item": ITEM, "aggregated_at": datetime.now(UTC).isoformat(), "line": LINE, "tasks": tasks,
            "pair": {"n": len(pr), **dict(Counter(x["status"] for x in pr.values())), "boundary_in_agree": sum(1 for x in pr.values() if x.get("boundary"))},
            "opus_used": _used_total()}
    # importance の盲検一致 (summary の参考)
    audit = {**_load("audit.jsonl"), **_load("audit_expand.jsonl")}
    rows = _rows()
    imp = [(json.loads(rows[i]["row"]["messages"][-1]["content"])["importance"], r["result"]["importance"], r["result"]["boundary"]) for i, r in audit.items() if r["ok"] and r["task"] == "summary"]
    if imp:
        nb = [(a, b) for a, b, bd in imp if not bd]
        summ["summary_importance"] = {"n": len(imp), "boundary": len(imp) - len(nb), "exact_agree_nonboundary": sum(a == b for a, b in nb), "n_nonboundary": len(nb),
                                      "high_agree_nonboundary": sum((a == "high") == (b == "high") for a, b in nb)}
    (OUT / "summary.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(summ, ensure_ascii=False, indent=1))
    return 0


# ---------------------------------------------------------------- 全数監査


def cmd_expand() -> int:
    plan = _plan()
    summ = json.loads((OUT / "summary.json").read_text("utf-8"))
    pops = _populations()
    sampled = {i["id"] for i in _items() if i["phase"] == "sample"}
    over = [t for t, v in summ["tasks"].items() if v["upper_over_line"] and not v["full_audit"]]
    expanded = _load("audit_expand.jsonl")
    used = _used_total()
    remaining = TOTAL_CAP - used - RELABEL_RESERVE
    plan_rows: list[dict[str, Any]] = []
    decision: dict[str, str] = {}
    for t in sorted(over, key=lambda t: len(pops[t])):
        rest = [r for r in pops[t] if r["id"] not in sampled]
        todo = [r for r in rest if not expanded.get(r["id"], {}).get("ok")]
        need = int(len(todo) * 1.25) + 1
        if need > remaining:
            decision[t] = f"見送り (見積り {need} 回 > 残り {remaining} 回)"
            continue
        decision[t] = f"全数 (残り {len(rest)} 行、見積り {need} 回)"
        remaining -= need
        plan_rows.extend({**r, "phase": "expand"} for r in rest)
    (OUT / "expand_decision.json").write_text(json.dumps({"over_line": over, "decision": decision}, ensure_ascii=False, indent=1), "utf-8")
    print(decision)
    if not plan_rows:
        return 0
    path = OUT / "items_expand.jsonl"
    c.append_jsonl(path, [r for r in plan_rows if r["id"] not in {x["id"] for x in (c.read_jsonl(path) if path.exists() else [])}])
    code = _audit_items(plan_rows, "expand", EXPAND_LIMIT, "audit_expand.jsonl")
    return code or cmd_confirm("expand")


# ---------------------------------------------------------------- 付け直し


_LABEL_KEYS = {"kind": ["kind"], "triage": ["importance"], "pir": ["matched"], "axes": None, "judgment": None, "summary": ["category"], "pir_focus": []}
_FREE_JUDGMENT = {"rationale", "subject_rationale", "technical", "event_date", "compromise_date"}


def _parse(text: str) -> dict[str, Any] | None:
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        o = json.loads(s)
    except json.JSONDecodeError:
        return None
    return o if isinstance(o, dict) else None


def _label_view(task: str, o: dict[str, Any]) -> Any:
    keys = _LABEL_KEYS[task]
    if task == "judgment":
        return {k: v for k, v in o.items() if k not in _FREE_JUDGMENT}
    if keys is None:
        return o
    return {k: o.get(k) for k in keys}


async def _relabel_chunk(targets: list[dict[str, Any]], budget: Budget, rows: dict[str, dict[str, Any]], store: dict[str, dict[str, Any]]) -> None:
    sem = asyncio.Semaphore(CONCURRENCY)
    for rnd in (1, 2):
        rubric = f"{RELABEL_RUBRIC}\n<!-- {RELABEL_RUBRIC_ID}-r{rnd} -->"

        async def one(t: dict[str, Any], rubric: str = rubric, rnd: int = rnd) -> None:
            d = rows[t["id"]]
            m = c.other_material(d["row"])
            async with sem:
                v = await call("入力の指示どおりの出力 (JSON の文字列) を作ってください。" + ("" if rnd == 1 else " (独立の 2 回目)"), {"入力": m["input"]}, RelabelOut, rubric=rubric,
                               effort=c.EFFORT_OTHER, budget=budget, max_tokens=4000, dry=False)
            rec = store.setdefault(t["id"], {"id": t["id"], "task": t["task"]})
            rec[f"r{rnd}"] = v.output if v else None

        await asyncio.gather(*[one(t) for t in targets])


async def _reaudit_chunk(targets: list[dict[str, Any]], budget: Budget, rows: dict[str, dict[str, Any]], store: dict[str, dict[str, Any]]) -> None:
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(t: dict[str, Any]) -> None:
        rec = store[t["id"]]
        d = rows[t["id"]]
        m = c.other_material(d["row"])
        async with sem:
            v = await call(c.QUESTIONS[("other", 1)] + " (付け直しの再監査)", {"課題": t["task"], "入力": m["input"], "教師の出力": rec["r1"]}, c.OtherAudit,
                           rubric=c.OTHER_RUBRIC + f"\n<!-- {c.OTHER_RUBRIC_ID}-reaudit -->", effort=c.EFFORT_OTHER, budget=budget, max_tokens=3000, dry=False)
        rec["reaudit_ok"] = v is not None
        rec["reaudit_heavy"] = bool(v and any(f.severity == "重い" for f in v.findings))
        if t["task"] == "pir_focus":
            async with sem:
                v2 = await call(c.QUESTIONS[("other", 1)] + " (付け直しの再監査・2 本目)", {"課題": t["task"], "入力": m["input"], "教師の出力": rec["r2"]}, c.OtherAudit,
                                rubric=c.OTHER_RUBRIC + f"\n<!-- {c.OTHER_RUBRIC_ID}-reaudit2 -->", effort=c.EFFORT_OTHER, budget=budget, max_tokens=3000, dry=False)
            rec["reaudit2_ok"] = v2 is not None
            rec["reaudit2_heavy"] = bool(v2 and any(f.severity == "重い" for f in v2.findings))

    await asyncio.gather(*[one(t) for t in targets])


def cmd_relabel() -> int:
    plan = _plan()
    errs = {k: v for k, v in row_errors().items() if v["heavy"]}
    rows = _rows()
    store = _load("relabel_raw.jsonl")
    targets = [{"id": i, "task": e["task"]} for i, e in sorted(errs.items()) if e["task"] != "summary" or True]
    left = TOTAL_CAP - _used_total()
    budget = Budget("relabel", left)
    code = 0
    try:
        todo = [t for t in targets if not (store.get(t["id"], {}).get("r1") and store.get(t["id"], {}).get("r2"))]
        code = _run_chunks("relabel", "relabel", todo, lambda ch: _relabel_chunk(ch, budget, rows, store), budget)
        if not code:
            cand = [t for t in targets if _agree(t, store, rows)[0] and "reaudit_ok" not in store[t["id"]]]
            code = _run_chunks("relabel", "reaudit", cand, lambda ch: _reaudit_chunk(ch, budget, rows, store), budget)
    finally:
        _save("relabel_raw.jsonl", store)
        _ledger("relabel", budget, c.EFFORT_OTHER, RELABEL_RUBRIC_ID)
    return code


def _agree(t: dict[str, Any], store: dict[str, dict[str, Any]], rows: dict[str, dict[str, Any]]) -> tuple[bool, dict[str, Any] | None]:
    rec = store.get(t["id"], {})
    if t["task"] == "pir_focus":  # 自由文: 分類欄が無い。2 本とも再監査を通ることを条件にする (cmd_relabel)
        return bool(rec.get("r1") and rec.get("r2")), {"text": rec.get("r1")}
    a, b = _parse(rec.get("r1") or ""), _parse(rec.get("r2") or "")
    if a is None or b is None:
        return False, None
    orig = json.loads(rows[t["id"]]["row"]["messages"][-1]["content"])
    if set(a) != set(orig):
        return False, None
    return _label_view(t["task"], a) == _label_view(t["task"], b), a


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["design", "pair", "sample", "confirm", "aggregate", "expand", "relabel"])
    args = ap.parse_args()
    sys.path.insert(0, str(c.ROOT))
    return {"design": cmd_design, "pair": cmd_pair, "sample": cmd_sample, "confirm": cmd_confirm, "aggregate": cmd_aggregate, "expand": cmd_expand, "relabel": cmd_relabel}[args.stage]()


if __name__ == "__main__":
    raise SystemExit(main())
