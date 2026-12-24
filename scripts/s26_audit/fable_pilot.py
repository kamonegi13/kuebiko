# ruff: noqa: E501
"""S26-TEACHER-AUDIT の簡易の試し (11-10): 審査役を Fable 5.2 に替えて、要約の importance を独立に見る。

判定ではない (教師の採否には使わない)。本格的に確かめる価値があるかの参考。
同じ物差し・同じ盲検の入力・effort high。審査役の名前と出力先だけが違う。

    .venv/bin/python -m scripts.s26_audit.fable_pilot plan   # 標本を固定 (Fable を呼ぶ前)
    .venv/bin/python -m scripts.s26_audit.fable_pilot run    # 30 回まで
    .venv/bin/python -m scripts.s26_audit.fable_pilot report
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from scripts.s26_audit import common as c
from scripts.s26_audit import run as r

PILOT_JUDGE = "claude-fable-5-2"
PILOT_DIR = c.OUT_DIR / "fable_pilot"
SEED = 20261110 + 52
N_PER_GROUP = 15
CALL_LIMIT = 30
CHANGED = ("high->medium", "medium->low", "medium->high", "low->medium")


def _opus_pass1() -> dict[str, dict[str, Any]]:
    return {x["id"]: x for x in c.read_jsonl(c.OUT_DIR / "pass1_summary.jsonl") if x["ok"]}


def plan() -> None:
    PILOT_DIR.mkdir(exist_ok=True)
    out = PILOT_DIR / "plan.json"
    if out.exists():
        raise SystemExit("plan.json は固定済み (上書きしない)")
    opus = _opus_pass1()
    items = [i for i in c.read_jsonl(c.OUT_DIR / "items.jsonl") if i["kind"] == "summary" and i["stratum"] in CHANGED and i["id"] in opus]
    items.sort(key=lambda i: i["id"])
    rng = random.Random(SEED)
    picked: list[dict[str, Any]] = []
    for is_boundary in (True, False):
        group = [i for i in items if opus[i["id"]]["result"]["boundary"] is is_boundary]
        picked += rng.sample(group, min(N_PER_GROUP, len(group)))
    doc = {
        "made_at": datetime.now(UTC).isoformat(), "judge": PILOT_JUDGE, "seed": SEED, "call_limit": CALL_LIMIT,
        "purpose": "参考のみ (判定ではない)。審査役を替えたとき、付け直した値と独立に一致するか・境界の割合が変わるか",
        "population": "監査の要約 180 件のうち付け直しで値が変わった層 (Opus の 1 回目が成功した行)",
        "groups": "Opus が境界とした行 15 / 境界としなかった行 15",
        "items": [{"id": i["id"], "stratum": i["stratum"], "opus_boundary": opus[i["id"]]["result"]["boundary"]} for i in picked],
    }
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), "utf-8")
    print("固定", len(picked), "件 sha256", c.sha256_file(out)[:16])


async def _run(items: list[dict[str, Any]], budget: r.Budget) -> None:
    await r.run_audit(items, pass_no=1, budget=budget, out_name="fable_pilot/pass1_summary.jsonl", dry=False)


def run() -> int:
    r._design()  # 凍結した物差し・dataset と同じであることを確かめる
    p = json.loads((PILOT_DIR / "plan.json").read_text("utf-8"))
    want = {x["id"] for x in p["items"]}
    items = [i for i in c.read_jsonl(c.OUT_DIR / "items.jsonl") if i["id"] in want]
    c.JUDGE = PILOT_JUDGE  # キャッシュのキーに審査役が入るので Opus の結果とは混ざらない
    budget = r.Budget("fable-pilot", CALL_LIMIT)
    sys.path.insert(0, str(c.ROOT))
    from scripts.replay._lock import adjudication_lock

    code = 0
    with adjudication_lock(c.LOCK, owner=f"{c.ITEM}:fable-pilot"):
        try:
            asyncio.run(_run(items, budget))
        except r.StopError as exc:
            print("止めた:", exc)
            code = 2
        finally:
            row = {"time": datetime.now(UTC).isoformat(), "item": c.ITEM, "stage": "fable-pilot", "judge": PILOT_JUDGE, "rubric": "s26-teacher-audit-v1",
                   "opus_calls_charged": 0, "other_calls_charged": budget.used, "budget_limit": budget.limit, "cache_hits": budget.hits, "n_failed": budget.failed, "refused": budget.refused}
            print(json.dumps(row, ensure_ascii=False))
            c.append_jsonl(c.LEDGER, [row])
            c.append_jsonl(PILOT_DIR / "ledger.jsonl", [row])
    return code


def report() -> None:
    p = json.loads((PILOT_DIR / "plan.json").read_text("utf-8"))
    opus = _opus_pass1()
    fab = {x["id"]: x for x in c.read_jsonl(PILOT_DIR / "pass1_summary.jsonl") if x["ok"]}
    out: dict[str, Any] = {"judge": PILOT_JUDGE, "n_plan": len(p["items"]), "n_ok": len(fab), "groups": {}}
    for is_b, name in ((True, "opus_boundary"), (False, "opus_not_boundary")):
        rows = [x for x in p["items"] if x["opus_boundary"] is is_b and x["id"] in fab]
        cnt: Counter[str] = Counter()
        for x in rows:
            old, new = x["stratum"].split("->")
            f, o = fab[x["id"]]["result"], opus[x["id"]]["result"]
            cnt["fable_eq_new"] += f["importance"] == new
            cnt["fable_eq_old"] += f["importance"] == old
            cnt["fable_eq_opus"] += f["importance"] == o["importance"]
            cnt["fable_boundary"] += bool(f["boundary"])
            cnt["fable_eq_new_and_not_boundary"] += f["importance"] == new and not f["boundary"]
        out["groups"][name] = {"n": len(rows), **cnt}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    (PILOT_DIR / "report.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["plan", "run", "report"])
    a = ap.parse_args()
    if a.stage == "plan":
        plan()
    elif a.stage == "run":
        return run()
    else:
        report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
