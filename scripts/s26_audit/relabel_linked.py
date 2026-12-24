# ruff: noqa: E501
"""S26-REBUILD-3b: Grok リンク付き要約 (v3x, 42 行) の importance を s26 の付け直し (v8r7) と同じ指示・手順で全数付け直す。

指示 = scripts/s26_imp の build_instruction(v8r7 の importance 節)、判定役 Opus 5.5・effort medium・4 件ずつ。
1 回目 (種 20261104)・2 回目 (種 20261105) を全行に当て、2 回の importance が一致した値を採る。割れた行だけ 3 回目 (種 20261106) の多数決
(3 値が割れたら medium + boundary)。判定役には今の importance を見せない (盲検)。専用ロック、同時 3 本。

    .venv/bin/python -m scripts.s26_audit.relabel_linked          # 結果は data/eval/s26_teacher_audit/rebuild3b/relabel_linked.json
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import scripts.s26_imp.opus as OP  # noqa: E402
from scripts.replay._lock import AdjudicationLockBusyError, adjudication_lock  # noqa: E402
from scripts.s26_imp.common import BatchVerdict, EFFORT_TEACHER, RUBRIC_ID, SEED_TEACHER, batch_items, build_instruction, instruction_sha, load_importance_section, read_jsonl  # noqa: E402
from scripts.s26_imp.opus import OpusBudget, append_ledger, judge_items, make_opus_judge  # noqa: E402
from scripts.s26_imp.protocol import majority_vote, representative, shuffled  # noqa: E402

OP.CONCURRENCY = 3
SRC = ROOT / "data/mlx/teacher/summary_s26_linked_v3x.jsonl"
OUT = ROOT / "data/eval/s26_teacher_audit/rebuild3b/relabel_linked.json"
LOCK = ROOT / "data/eval/adjudication_s26_rb3.lock"
BUDGET = OpusBudget("REBUILD3B-RELABEL", 93)  # 上限 int(93*1.3)=120
_T = re.compile(r"【記事タイトル】\n(.*?)\n\n【記事 ソース】\n(.*?)\n【記事 本文】\n", re.S)
_END = "\n\n---\n\n# フィールド別の判定基準"


def items() -> list[dict[str, Any]]:
    out = []
    for r in read_jsonl(SRC):
        u, m = r["messages"][0]["content"], r["meta"]
        t = _T.search(u)
        out.append({"id": f"{m['source_row_key']}:{m['body_sha'][:12]}", "title": t.group(1), "feed": t.group(2), "body": u[t.end() : u.rindex(_END)][:40_000]})
    return out


async def run(its: list[dict[str, Any]]) -> dict[str, Any]:
    instruction = build_instruction(load_importance_section())
    judge = make_opus_judge(BatchVerdict, instruction, effort=EFFORT_TEACHER, budget=BUDGET)
    by = {i["id"]: i for i in its}
    js: dict[str, list[dict[str, Any]]] = {i: [] for i in by}
    failed: list[str] = []
    for no, seed in ((1, SEED_TEACHER[0]), (2, SEED_TEACHER[1])):
        got, fl = await judge_items(batch_items(shuffled(its, seed)), pass_no=no, judge=judge)
        failed += fl
        for k, v in got.items():
            js[k].append(v)
    split = [k for k, v in js.items() if len(v) == 2 and v[0]["importance"] != v[1]["importance"]]
    if split:
        got, fl = await judge_items(batch_items(shuffled([by[k] for k in split], SEED_TEACHER[2])), pass_no=3, judge=judge)
        failed += fl
        for k, v in got.items():
            js[k].append(v)
    rows = []
    for k, v in js.items():
        if not v or k in failed:
            continue
        vote = majority_vote(v)
        rep = representative(v, vote.label)
        rows.append({"key": k, "label": vote.label, "boundary": vote.boundary, "n_judgments": len(v), "criterion": rep.get("criterion"), "reason": rep.get("reason"), "labels": [x["importance"] for x in v]})
    return {"rows": rows, "failed": sorted(set(failed)), "split_keys": split, "instruction_sha256": instruction_sha(instruction)}


def main() -> int:
    its = items()
    try:
        with adjudication_lock(LOCK, owner="S26-REBUILD-3B-RELABEL"):
            res = asyncio.run(run(its))
    except AdjudicationLockBusyError:
        print("ロックが塞がっている")
        return 75
    except OP.OpusStopError as e:
        print("停止", e)
        return 2
    finally:
        append_ledger("S26-REBUILD-3B-RELABEL", RUBRIC_ID, BUDGET, n_items=len(its))
    old = {i["id"]: json.loads(r["messages"][-1]["content"])["importance"] for i, r in zip(its, read_jsonl(SRC), strict=True)}
    for r in res["rows"]:
        r["old"] = old[r["key"]]
    res |= {"made_at": datetime.now(UTC).isoformat(), "opus_calls": BUDGET.used, "n": len(its),
            "matrix": dict(Counter(f"{r['old']}->{r['label']}" for r in res["rows"]))}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: res[k] for k in ("n", "opus_calls", "matrix", "failed", "split_keys")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
