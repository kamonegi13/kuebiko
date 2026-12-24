# ruff: noqa: E501
"""Opus で監査を回す (結果は adjudication_cache にあるので再実行で続きから)。

    .venv/bin/python -m scripts.s26_audit.run summary   # 要約 180 件 (1 回目、effort high)
    .venv/bin/python -m scripts.s26_audit.run other     # 要約以外 120 件 (1 回目)
    .venv/bin/python -m scripts.s26_audit.run pass2     # 自己一致 40 件
    .venv/bin/python -m scripts.s26_audit.run confirm   # 1 回目の重い指摘の確認
    --dry-run で Opus を呼ばずにキャッシュに無い件数だけ数える。

ホストで走らせる (claude-code-bridge は 127.0.0.1:8010)。終了コード 2 = 上限で止めた。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import sys
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from scripts.s26_audit import common as c

CONCURRENCY = 4
RETRIES = 2
MAX_TOKENS = {"summary": 4000, "other": 3000, "confirm": 2000}
REFUSAL_MARKERS = ("refusal", "拒否", "分類器", "classifier")


class StopError(RuntimeError):
    pass


def _ac() -> Any:
    sys.path.insert(0, str(c.ROOT / "data" / "mlx"))
    sys.path.insert(0, str(c.ROOT))
    return importlib.import_module("adjudication_cache")


class Budget:
    def __init__(self, stage: str, limit: int) -> None:
        self.stage, self.limit = stage, limit
        self.used = self.hits = self.failed = self.refused = 0

    def charge(self) -> None:
        if self.used + 1 > self.limit:
            raise StopError(f"{self.stage}: 上限 {self.limit} 回に達した")
        self.used += 1


async def call(question: str, inputs: dict[str, Any], schema: type[BaseModel], *, rubric: str, effort: str, budget: Budget, max_tokens: int, dry: bool) -> BaseModel | None:
    ac = _ac()
    for attempt in range(1 + RETRIES):
        q = question if attempt == 0 else f"{question} [再試行 {attempt}]"
        key = ac.make_key(q, inputs, schema, rubric=rubric, judge=c.JUDGE, effort=effort)
        cached = ac._state.get_cached(key, ac.CACHE_PATH)  # noqa: SLF001
        if cached is not None:
            budget.hits += 1
            return schema.model_validate(cached["result"])
        if dry:
            budget.used += 1
            return None
        budget.charge()
        try:
            res = await ac.adjudicate(q, inputs, schema, rubric=rubric, judge=c.JUDGE, effort=effort, max_tokens=max_tokens)
        except ac.LimitReached as exc:
            if any(m in str(exc) for m in REFUSAL_MARKERS):
                ac._state.streak = 0  # noqa: SLF001
                budget.refused += 1
                return None
            raise StopError(f"連続失敗の上限: {str(exc)[:200]}") from exc
        if res is not None:
            return res
    budget.failed += 1
    return None


def _design() -> dict[str, Any]:
    d = json.loads((c.OUT_DIR / "design.json").read_text("utf-8"))
    files = d["dataset_files_sha256"]
    for rel, sha in files.items():
        if c.sha256_file(c.ROOT / rel) != sha:
            raise SystemExit(f"凍結後にファイルが変わった: {rel}")
    srub = c.summary_rubric(c.load_importance_section())
    want = d["rubrics"]
    if c.sha256_text(srub) != want[c.SUMMARY_RUBRIC_ID]["sha256"] or c.sha256_text(c.OTHER_RUBRIC) != want[c.OTHER_RUBRIC_ID]["sha256"] or c.sha256_text(c.CONFIRM_RUBRIC) != want[c.CONFIRM_RUBRIC_ID]["sha256"]:
        raise SystemExit("物差しの文が凍結と違う")
    return d


def _rows() -> dict[str, dict[str, Any]]:
    return {f"{d['split']}:{d['line']}": d for d in c.load_dataset()}


def _inputs(item: dict[str, Any], d: dict[str, Any]) -> dict[str, Any]:
    if c.row_sha(d["row"]) != item["row_sha"]:
        raise SystemExit(f"行の sha が凍結と違う: {item['id']}")
    if item["kind"] == "summary":
        m = c.summary_material(d["row"])
        return {"見出し": m["title"], "配信元": m["feed"], "記事本文": m["body"], "教師の要約 JSON (importance を外した)": m["output"]}
    m = c.other_material(d["row"])
    return {"課題": item["task"], "入力": m["input"], "教師の出力": m["output"]}


def _rubric(kind: str, pass_no: int) -> tuple[str, str, type[BaseModel], str]:
    if kind == "summary":
        text, rid, schema, effort = c.summary_rubric(c.load_importance_section()), c.SUMMARY_RUBRIC_ID, c.SummaryAudit, c.EFFORT_SUMMARY
    else:
        text, rid, schema, effort = c.OTHER_RUBRIC, c.OTHER_RUBRIC_ID, c.OtherAudit, c.EFFORT_OTHER
    tag = rid + (c.PASS2_SUFFIX if pass_no == 2 else "")
    return f"{text}\n<!-- {tag} -->", tag, schema, effort


async def run_audit(items: list[dict[str, Any]], *, pass_no: int, budget: Budget, out_name: str, dry: bool) -> None:
    rows = _rows()
    sem = asyncio.Semaphore(CONCURRENCY)
    results: list[dict[str, Any]] = []

    async def one(it: dict[str, Any]) -> None:
        rubric, tag, schema, effort = _rubric(it["kind"], pass_no)
        q = c.QUESTIONS[("summary" if it["kind"] == "summary" else "other", pass_no)]
        async with sem:
            v = await call(q, _inputs(it, rows[it["id"]]), schema, rubric=rubric, effort=effort, budget=budget, max_tokens=MAX_TOKENS[it["kind"]], dry=dry)
        results.append({"id": it["id"], "kind": it["kind"], "stratum": it["stratum"], "pass": pass_no, "rubric": tag, "ok": v is not None, "result": v.model_dump() if v else None})

    # 効果の大きい effort を揃えるため kind ごとに順に回す (環境変数 CLAUDECODE_EFFORT の競合を避ける)
    for kind in ("summary", "other"):
        group = [i for i in items if i["kind"] == kind]
        try:
            await asyncio.gather(*[one(i) for i in group])
        except StopError:
            _write(results, out_name, dry)
            raise
    _write(results, out_name, dry)


def _write(results: list[dict[str, Any]], out_name: str, dry: bool) -> None:
    if dry:
        return
    path = c.OUT_DIR / out_name
    done = {r["id"]: r for r in c.read_jsonl(path)} if path.exists() else {}
    for r in results:
        if r["ok"] or r["id"] not in done:
            done[r["id"]] = r
    path.write_text("".join(json.dumps(done[k], ensure_ascii=False) + "\n" for k in sorted(done)), "utf-8")


async def run_confirm(budget: Budget, dry: bool) -> None:
    rows = _rows()
    items = {i["id"]: i for i in c.read_jsonl(c.OUT_DIR / "items.jsonl")}
    pass1 = [r for name in ("pass1_summary.jsonl", "pass1_other.jsonl") if (c.OUT_DIR / name).exists() for r in c.read_jsonl(c.OUT_DIR / name)]
    targets = [r for r in pass1 if r["ok"] and any(f["severity"] == "重い" for f in r["result"]["findings"])]
    targets.sort(key=lambda r: r["id"])
    sem = asyncio.Semaphore(CONCURRENCY)
    results: list[dict[str, Any]] = []
    rubric = f"{c.CONFIRM_RUBRIC}\n<!-- {c.CONFIRM_RUBRIC_ID} -->"

    async def one(r: dict[str, Any]) -> None:
        it = items[r["id"]]
        heavy = [f for f in r["result"]["findings"] if f["severity"] == "重い"]
        findings = [{"id": f"指摘{n + 1}", "kind": f["kind"], "quote": f["quote"], "reason": f["reason"]} for n, f in enumerate(heavy)]
        inputs = {**_inputs(it, rows[it["id"]]), "指摘": findings}
        async with sem:
            v = await call(c.QUESTIONS[("confirm", 1)], inputs, c.ConfirmVerdict, rubric=rubric, effort=c.EFFORT_OTHER, budget=budget, max_tokens=MAX_TOKENS["confirm"], dry=dry)
        results.append({"id": r["id"], "n_heavy": len(heavy), "ok": v is not None, "result": v.model_dump() if v else None})

    try:
        await asyncio.gather(*[one(r) for r in targets])
    finally:
        _write(results, "confirm.jsonl", dry)
    print("確認の対象", len(targets))


def _ledger(budget: Budget, stage: str, dry: bool) -> None:
    row = {"time": datetime.now(UTC).isoformat(), "item": c.ITEM, "stage": stage, "judge": c.JUDGE, "rubric": "s26-teacher-audit-v1",
           "opus_calls_charged": budget.used, "budget_limit": budget.limit, "cache_hits": budget.hits, "n_failed": budget.failed, "refused": budget.refused}
    print(json.dumps(row, ensure_ascii=False))
    if not dry:
        c.append_jsonl(c.LEDGER, [row])
        c.append_jsonl(c.OUT_DIR / "opus_ledger.jsonl", [row])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["summary", "other", "pass2", "confirm"])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    d = _design()
    budget = Budget(args.stage, d["opus_budget"]["stage_limits"][args.stage])
    items = c.read_jsonl(c.OUT_DIR / "items.jsonl")
    if c.sha256_text("".join(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n" for i in items)) != d["sample"]["items_jsonl_sha256"]:
        raise SystemExit("items.jsonl が凍結と違う")
    sys.path.insert(0, str(c.ROOT))
    from scripts.replay._lock import adjudication_lock

    code = 0
    with adjudication_lock(c.LOCK, owner=f"{c.ITEM}:{args.stage}"):
        try:
            if args.stage == "summary":
                asyncio.run(run_audit([i for i in items if i["kind"] == "summary"], pass_no=1, budget=budget, out_name="pass1_summary.jsonl", dry=args.dry_run))
            elif args.stage == "other":
                asyncio.run(run_audit([i for i in items if i["kind"] == "other"], pass_no=1, budget=budget, out_name="pass1_other.jsonl", dry=args.dry_run))
            elif args.stage == "pass2":
                asyncio.run(run_audit([i for i in items if i["pass2"]], pass_no=2, budget=budget, out_name="pass2.jsonl", dry=args.dry_run))
            else:
                asyncio.run(run_confirm(budget, args.dry_run))
        except StopError as exc:
            print("止めた:", exc)
            code = 2
        finally:
            _ledger(budget, args.stage, args.dry_run)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
