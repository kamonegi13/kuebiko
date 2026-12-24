"""判定集の各文に F0・FA・FB・FC を当てて確率を記録する (使い捨てコンテナで実行)。

    docker compose run --rm --no-deps -T -e LLM_USAGE_LOCAL=0 -e GENERATION_INPUT_RECORD=0 \
      -v $PWD/src:/app/src:ro -v $PWD/scripts:/app/scripts:ro -v $PWD/data:/app/data \
      kuebiko python scripts/claim_probe_v2/measure.py --model kuebiko-sft:s26r

出力: data/eval/claim_probe_v2/scores_<model>.jsonl (1 文 1 行、追記・再開可)。
毎時の保守チェーンの帯 (毎時 :57〜:14 と :27〜:41) は待つ (本番の GPU を取り合わない)。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ollama  # noqa: E402
from forms import FORMS, cheap_features  # noqa: E402

from src.config_loader import load_app_config  # noqa: E402
from src.tools.decision_probe import probe_choice  # noqa: E402
from src.tools.model_tiers import Step  # noqa: E402

DIR = ROOT / "data" / "eval" / "claim_probe_v2"
JST = ZoneInfo("Asia/Tokyo")
_BUSY = [(0, 20)]  # 11-28 調整役の規則: 毎時 :00-:20 は GPU を使わない


def wait_quiet(polite: bool) -> None:
    if not polite:
        return
    while True:
        m = datetime.now(JST).minute
        if not any(a <= m < b for a, b in _BUSY):
            return
        time.sleep(30)


async def run(model: str, polite: bool, only: set[str] | None, tag: str = "") -> None:
    config = load_app_config()
    client = ollama.AsyncClient(host=config.ollama_base_url, timeout=300)
    out = DIR / f"scores_{model.replace(':', '_')}{tag}.jsonl"
    done = set()
    if out.exists():
        done = {json.loads(ln)["id"] for ln in out.open(encoding="utf-8")}
    items = [json.loads(ln) for ln in (DIR / "items.jsonl").open(encoding="utf-8")]
    calls = {"n": 0}

    async def probe(q: str, choices: tuple[str, ...]) -> dict[str, float] | None:
        wait_quiet(polite)
        calls["n"] += 1
        return await probe_choice(
            Step.PIR_FOCUS_CLAIM_JUDGE, q, choices, config=config, client=client, model=model
        )

    todo = [it for it in items if it["id"] not in done and (only is None or it["source"] in only)]
    print(f"model={model} todo={len(todo)} done={len(done)}", flush=True)
    for n, it in enumerate(todo, start=1):
        wait_quiet(polite)
        t0 = time.monotonic()
        row: dict[str, Any] = {"id": it["id"], "model": model}
        for name, fn in FORMS.items():
            c0 = calls["n"]
            row[name] = await fn(it["sentence"], it["evidence"], probe)
            row[f"{name}_calls"] = calls["n"] - c0
        row.update(cheap_features(it["sentence"], it["evidence"]))
        row["seconds"] = round(time.monotonic() - t0, 2)
        with out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        if n % 20 == 0:
            print(f"{n}/{len(todo)} last={row['seconds']}s", flush=True)
    await client.close()  # type: ignore[no-untyped-call]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--no-polite", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--tag", default="", help="出力名の接尾辞 (書式の比較など)")
    a = ap.parse_args()
    only = set(a.only.split(",")) if a.only else None
    asyncio.run(run(a.model, not a.no_polite, only, a.tag))


if __name__ == "__main__":
    main()
