# ruff: noqa: E501
"""意味の関門 v1 の確率を記録する (使い捨てコンテナで 1 プロセス、scripts/gpu_eval_lock.sh の下で)。

    scripts/gpu_eval_lock.sh docker compose run --rm --no-deps -T \\
      -e LLM_USAGE_LOCAL=0 -e SHADOW_EVENT_SINK=0 -e DECISION_PROBE_GEMMA4_FORMAT=1 \\
      -e PGOPTIONS='-c default_transaction_read_only=on' \\
      -v <worktree>/src:/app/src:ro -v <worktree>/scripts:/app/scripts:ro \\
      kuebiko python scripts/semantic_gates_v1/probe.py --model kuebiko-sft:s26r

本番の関数 (``GateSpec.question`` → ``decision_probe.probe_choice``) をそのまま呼ぶ。記録の表は書かない。
出力: data/eval/semantic_gates_v1/scores_<集合>.jsonl (追記・再開可)。毎時 :00〜:20 と 19:00〜20:30 (JST) に
入ったら書いたところで止まる (再実行で続き)。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.config_loader import load_app_config  # noqa: E402
from src.semantic_gates.article_scope import ARTICLE_SCOPE  # noqa: E402
from src.semantic_gates.claim_direction import CLAIM_DIRECTION, direction_inputs  # noqa: E402
from src.semantic_gates.spec import GateSpec, input_sha  # noqa: E402
from src.tools.decision_probe import probe_choice  # noqa: E402
from src.tools.probe_format import probe_format_for  # noqa: E402

DIR = ROOT / "data" / "eval" / "semantic_gates_v1"
JST = ZoneInfo("Asia/Tokyo")


def _busy() -> bool:
    now = datetime.now(JST)
    m = now.hour * 60 + now.minute
    return now.minute < 20 or 19 * 60 <= m < 20 * 60 + 30


def _tasks(name: str) -> tuple[GateSpec, list[tuple[str, dict[str, str]]]]:
    rows = [json.loads(x) for x in (DIR / f"{name}.jsonl").read_text().splitlines()]
    if name.startswith("scope"):
        return ARTICLE_SCOPE, [
            (r["article_id"], {"title": r["title"], "summary": r["summary"]}) for r in rows
        ]
    out = []
    for r in rows:
        inp = direction_inputs(r["hypothesis"], r["claim"])
        if inp is not None and r["claim"].strip():
            out.append((r["id"], inp))
    return CLAIM_DIRECTION, out


async def _run(name: str, model: str) -> str:
    spec, tasks = _tasks(name)
    path = DIR / f"scores_{name}.jsonl"
    done = {json.loads(x)["id"] for x in path.read_text().splitlines()} if path.exists() else set()
    config = load_app_config()
    fmt = probe_format_for(spec.step.value)
    with path.open("a") as fh:
        for sid, inputs in tasks:
            if sid in done:
                continue
            if _busy():
                return "paused"
            probs: Any = await probe_choice(
                spec.step, spec.question(inputs), spec.choices, config=config, model=model
            )
            fh.write(
                json.dumps(
                    {
                        "id": sid,
                        "probs": probs,
                        "model": model,
                        "probe_format": fmt,
                        "question_version": spec.question_version,
                        "input_sha": input_sha(spec, inputs),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            fh.flush()
    return "done"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--sets", default="scope_gold,direction_pop,scope_pop")
    a = ap.parse_args()
    for name in a.sets.split(","):
        state = asyncio.run(_run(name, a.model))
        print(name, state, flush=True)
        if state == "paused":
            return


if __name__ == "__main__":
    main()
