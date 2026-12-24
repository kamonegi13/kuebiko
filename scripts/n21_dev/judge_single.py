#!/usr/bin/env python3
"""1 腕の事象ニュースの重い違反の監査 (Opus、1 入力あたり最大 2 回: 内容監査 → 重い指摘の確認)。

    uv run python -m scripts.n21_dev.judge_single --arm data/eval/n21_eventnews_dev/arms/n20rd_on/eventnews.jsonl --dry-run
    uv run python -m scripts.n21_dev.judge_single --arm <同上>

材料・出力の文と rubric は EVAL-N20 の審査と同じ (scripts/n20_e1_judge/material.py の事象ニュースの材料、
scripts/n20_audit の CONTENT_RUBRIC / CONFIRM_RUBRIC)。n20_e1_judge は branch feat/n20-e1-judge の作業ツリー
(N20_JUDGE_WT) にあるため material.py だけをファイルで読む。結果は <items のあるディレクトリ>/judge/single.jsonl
(再実行で続きから)。Opus の回数は budget (OpusBudget、見積もり 2 × 件数) で止まる。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.n20_audit import rubric as rb  # noqa: E402
from scripts.n20_audit.opus import OpusBudget, OpusStopError, judge  # noqa: E402
from scripts.n20_audit.stats import locate_quote, split_claims  # noqa: E402

WT = Path(os.environ.get("N20_JUDGE_WT", "/path/to/kuebiko-wt"))
DEV = ROOT / "data/eval/n21_eventnews_dev"
CONTENT_MAX_TOKENS = 4000
CONFIRM_MAX_TOKENS = 2000


def _material_module() -> Any:
    spec = importlib.util.spec_from_file_location("n20_e1_material", WT / "scripts/n20_e1_judge/material.py")
    if spec is None or spec.loader is None:
        raise SystemExit(f"material.py が読めない: {WT}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _jl(p: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in p.open(encoding="utf-8") if x.strip()] if p.exists() else []


async def audit(mt: Any, item: dict[str, Any], arm_row: dict[str, Any], budget: OpusBudget) -> dict[str, Any] | None:
    output = mt.render_output("eventnews", arm_row.get("output"))
    if not output:
        return {"id": item["id"], "no_output": True, "findings": [], "confirmed_heavy": []}
    inputs = {"task_note": mt.TASK_NOTES["eventnews"], "material_complete": True,
              "material": mt.MATERIAL["eventnews"](item), "output": output}
    a = await judge(rb.content_question(1), inputs, rb.ContentAudit, rubric=f"[rubric {rb.RUBRIC_ID}]\n{rb.CONTENT_RUBRIC}",
                    budget=budget, max_tokens=CONTENT_MAX_TOKENS)
    if a is None:
        return None
    claims = split_claims(output)
    cands = [{"id": f"f{n}", "quote": f.quote, "kind": f.kind, "reason": f.reason}
             for n, f in enumerate(a.findings) if f.severity == "重い" and locate_quote(f.quote, claims)[0]]
    confirmed: list[str] = []
    if cands:
        v = await judge(rb.confirm_question(), {**inputs, "findings": cands}, rb.ConfirmVerdict,
                        rubric=f"[rubric {rb.CONFIRM_ID}]\n{rb.CONFIRM_RUBRIC}", budget=budget, max_tokens=CONFIRM_MAX_TOKENS)
        if v is None:
            return None
        confirmed = [i.id for i in v.items if i.verdict == "重い違反"]
    return {"id": item["id"], "no_output": False, "findings": [f.model_dump() for f in a.findings],
            "heavy_candidates": cands, "confirmed_heavy": confirmed}


async def main_async(a: argparse.Namespace) -> int:
    mt = _material_module()
    items = {str(r["id"]): r for r in _jl(DEV / "items_eventnews.jsonl") if not r.get("spare")}
    arm = {str(r["id"]): r for r in _jl(Path(a.arm)) if int(r["run_no"]) == a.run_no}
    # 腕ごとに分ける (例 arms/n20rd_on と arms/n20rd_on_v8)
    out = DEV / "judge" / f"single_{Path(a.arm).parent.name}_run{a.run_no}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {str(r["id"]) for r in _jl(out)}
    todo = [i for i in items if i in arm and i not in done]
    print(f"入力 {len(items)} 腕あり {len(arm)} 済み {len(done)} 残り {len(todo)} → Opus 最大 {2 * len(todo)} 回", flush=True)
    if a.dry_run:
        return 0
    budget = OpusBudget(stage="n21_dev_single", estimate=2 * len(items))
    sem = asyncio.Semaphore(3)

    async def one(iid: str) -> None:
        async with sem:
            res = await audit(mt, items[iid], arm[iid], budget)
            if res is not None:
                with out.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(res, ensure_ascii=False) + "\n")

    try:
        await asyncio.gather(*[one(i) for i in todo])
    except OpusStopError as e:
        print(f"止めた: {e}", file=sys.stderr)
        return 2
    rows = _jl(out)
    heavy = sum(1 for r in rows if r["confirmed_heavy"])
    print(f"完了 {len(rows)} 件 / 重い違反のある入力 {heavy} / Opus {budget.as_dict()}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--arm", required=True, help="gen_arm.py の出力 (eventnews.jsonl)")
    p.add_argument("--run-no", type=int, default=1)
    p.add_argument("--dry-run", action="store_true")
    return asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
