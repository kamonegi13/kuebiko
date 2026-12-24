# ruff: noqa: E501
"""S26-REBUILD-3b: 直した行 (importance を付け替えた linked 要約 9 行 + 確度を直した ach_aux 1 行) を最終の dataset で再監査する。
S26-TEACHER-AUDIT の物差し (OTHER_RUBRIC / CONFIRM_RUBRIC、盲検) をそのまま使う。専用ロック・同時 3 本。結果は rebuild3b/reaudit.json。

    .venv/bin/python -m scripts.s26_audit.rebuild3b_audit --dataset data/mlx/dataset_s26_rb3_sirword
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from typing import Any

from scripts.s26_audit import common as c
from scripts.s26_audit.run import Budget, call

OUT = c.OUT_DIR / "rebuild3b"
LOCK = c.ROOT / "data/eval/adjudication_s26_rb3.lock"
AUX_SHA_PREFIX = "64247e7e"
LIMIT = 40


def targets() -> dict[str, str]:
    t = {}
    for r in c.read_jsonl(c.ROOT / "data/mlx/teacher/summary_s26_linked_v3y.jsonl"):
        if r["meta"].get("importance_relabel"):
            t[r["meta"]["source_row_key"]] = "summary_linked_relabeled"
    return t


async def run(ds: str) -> dict[str, Any]:
    tg = targets()
    rows = []
    for s in ("train", "valid"):
        for i, r in enumerate(c.read_jsonl(c.ROOT / ds / f"{s}.jsonl")):
            sha = str(r.get("meta", {}).get("input_sha", ""))
            srk = str(r.get("meta", {}).get("source_row_key", ""))
            if (srk in tg and r["meta"].get("origin") == "linked_s25") or sha.startswith(AUX_SHA_PREFIX):
                rows.append({"id": f"{s}:{i}", "stratum": tg.get(srk, "ach_aux_fixed"), "task": c.task_of(r), "row": r})
    budget = Budget("rb3b", LIMIT)
    sem = asyncio.Semaphore(3)
    r1 = f"{c.OTHER_RUBRIC}\n<!-- {c.OTHER_RUBRIC_ID} -->"
    rc = f"{c.CONFIRM_RUBRIC}\n<!-- {c.CONFIRM_RUBRIC_ID} -->"
    out = []

    async def one(it: dict[str, Any]) -> None:
        m = c.other_material(it["row"])
        inp = {"課題": it["task"], "入力": m["input"], "教師の出力": m["output"]}
        async with sem:
            v = await call(c.QUESTIONS[("other", 1)], inp, c.OtherAudit, rubric=r1, effort=c.EFFORT_OTHER, budget=budget, max_tokens=3000, dry=False)
        res = {"id": it["id"], "stratum": it["stratum"], "ok": v is not None, "heavy": [], "confirm": []}
        if v is not None:
            heavy = [f for f in v.model_dump()["findings"] if f["severity"] == "重い"]
            res["heavy"] = heavy
            if heavy:
                fs = [{"id": f"指摘{n + 1}", "kind": f["kind"], "quote": f["quote"], "reason": f["reason"]} for n, f in enumerate(heavy)]
                async with sem:
                    cv = await call(c.QUESTIONS[("confirm", 1)], {**inp, "指摘": fs}, c.ConfirmVerdict, rubric=rc, effort=c.EFFORT_OTHER, budget=budget, max_tokens=2000, dry=False)
                res["confirm"] = [x["verdict"] for x in cv.model_dump()["items"]] if cv else ["未完了"]
        out.append(res)

    try:
        await asyncio.gather(*(one(i) for i in rows))
    finally:
        pass
    return {"made_at": datetime.now(UTC).isoformat(), "dataset": ds, "n": len(rows), "opus_calls": budget.used, "results": sorted(out, key=lambda x: x["id"])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="data/mlx/dataset_s26_rb3_sirword")
    a = ap.parse_args()
    sys.path.insert(0, str(c.ROOT))
    from scripts.replay._lock import adjudication_lock

    OUT.mkdir(parents=True, exist_ok=True)
    with adjudication_lock(LOCK, owner="S26-REBUILD-3B-REAUDIT"):
        res = asyncio.run(run(a.dataset))
    (OUT / "reaudit.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    c.append_jsonl(c.LEDGER, [{"time": res["made_at"], "item": "S26-REBUILD-3B-REAUDIT", "judge": c.JUDGE, "opus_calls_charged": res["opus_calls"], "budget_limit": LIMIT}])
    bad = [r for r in res["results"] if "重い違反" in r["confirm"] or not r["ok"]]
    print(json.dumps({"n": res["n"], "opus_calls": res["opus_calls"], "heavy_confirmed_or_failed": [(r["id"], r["stratum"], r["confirm"]) for r in bad]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
