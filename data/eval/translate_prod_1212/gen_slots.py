"""枠 (識別子・数量) で本番の 200 チャンクを再翻訳する (実行は GPU の空き時間・使い捨てコンテナ)。

    scripts/gpu_eval_lock.sh docker compose run --rm --no-deps -T kuebiko \
        python /app/data/eval/translate_prod_1212/gen_slots.py <arm>

腕:
  base       旗 0 (本番の今の経路。再現性の確認 = 保存済みの訳と同じ分布か)
  ident      TRANSLATE_IDENTIFIER_SLOTS=1
  ident_qty  TRANSLATE_IDENTIFIER_SLOTS=1 + TRANSLATE_QUANTITY_SLOTS=1

本番と同じ翻訳関数 (``body_translator._translate_chunk``: 素通し・保持行・化けの検査を含む)・
同じモデル割当 (``build_llm_for(Step.ARTICLE_TRANSLATE)``)・同じ設定 (温度・上限) で訳す。
素通し (TRANSLATE_RETAIN_PASSTHROUGH) などの旗は環境の値のまま (本番と同じ値で流すこと)。
DB には書かない。出力 items_slots_<arm>.jsonl は元の行 + ``slots_ja`` (失敗は ``slots_error``)。
途中から再開できる (既に書いた uid は飛ばす)。凍結物 items.jsonl は変更しない。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ARMS: dict[str, dict[str, str]] = {
    "base": {"TRANSLATE_IDENTIFIER_SLOTS": "0", "TRANSLATE_QUANTITY_SLOTS": "0"},
    "ident": {"TRANSLATE_IDENTIFIER_SLOTS": "1", "TRANSLATE_QUANTITY_SLOTS": "0"},
    "ident_qty": {"TRANSLATE_IDENTIFIER_SLOTS": "1", "TRANSLATE_QUANTITY_SLOTS": "1"},
}
ITEMS = HERE / "items.jsonl"


def out_path(arm: str) -> Path:
    return HERE / f"items_slots_{arm}.jsonl"


def load_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x.strip()]


async def translate_all(arm: str) -> int:
    from src.config_loader import load_app_config
    from src.cti.body_translator import _translate_chunk  # 本番の 1 チャンクの経路
    from src.tools.model_tiers import Step, build_llm_for

    llm = build_llm_for(Step.ARTICLE_TRANSLATE, load_app_config())
    path = out_path(arm)
    done = {r["uid"] for r in load_rows(path)}
    failed = 0
    with path.open("a", encoding="utf-8") as fh:
        for it in load_rows(ITEMS):
            if it["uid"] in done:
                continue
            row = dict(it)
            try:
                row["slots_ja"] = await _translate_chunk(
                    llm, it["source"], int(it["chunk_idx"]), int(it["chunk_total"])
                )
            except Exception as exc:  # noqa: BLE001 - 評価の道具: 失敗は行に残して続ける
                row["slots_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
                failed += 1
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
    print(f"arm={arm} model={llm.model} failed={failed} -> {path.name}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in ARMS:
        print(__doc__)
        return 1
    os.environ.update(ARMS[argv[1]])  # 腕の旗 (本番の他の旗は環境のまま)
    return asyncio.run(translate_all(argv[1]))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
