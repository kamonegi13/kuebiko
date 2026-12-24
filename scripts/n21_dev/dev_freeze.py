#!/usr/bin/env python3
"""n21 の事象ニュースの帰属関門の開発用標本 40 件を抽出する (EVAL-N20 の凍結とは素)。

    uv run python scripts/n21_dev/dev_freeze.py --freeze-jst "2026-11-16 08:00" --dry-run   # 件数だけ
    uv run python scripts/n21_dev/dev_freeze.py --freeze-jst "2026-11-16 08:00"             # 書く

scripts/n20_e1/freeze.py を再利用する (往復検査・R18.2 の閉包による汚染除外・層の配分は同じ)。違いは 3 つだけ:
  1. 出力先 = data/eval/n21_eventnews_dev (EVAL の manifest は触らない)
  2. 事象ニュースだけ・複数記事 (members >= 2) だけ・合計 40 (層 2 / 3-5 / 6+ は freeze.py と同じ比例配分)
  3. EVAL の凍結済み items (本採用 + 予備) の item_id と、その記事を 1 件でも共有する事象を除く
母集団の窓は freeze.py と同じ (開始 11-10 21:16 JST、終わりは --freeze-jst)。DB は read-only、LLM なし。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts/gpu_window"))

from scripts.n20_e1 import core, freeze  # noqa: E402

DEV_DIR = ROOT / "data/eval/n21_eventnews_dev"
EVAL_ITEMS = ROOT / "data/eval/n20_e1/items_eventnews.jsonl"
DEV_TOTAL = 40


def _frozen() -> tuple[set[str], set[str]]:
    items = [json.loads(x) for x in EVAL_ITEMS.open(encoding="utf-8") if x.strip()]
    ids = {str(i["input"]["item_id"]) for i in items}
    arts = {str(m["article_id"]) for i in items for m in i["input"].get("members") or []}
    return ids, arts


def main() -> int:
    frozen_ids, frozen_arts = _frozen()
    orig_load = freeze.load_rows

    def load_disjoint(start_utc: str, end_utc: str) -> list[dict[str, Any]]:
        out = []
        for r in orig_load(start_utc, end_utc):
            if r["step"] != "eventnews" or not r.get("input_json"):
                continue
            inp = json.loads(r["input_json"]) if isinstance(r["input_json"], str) else r["input_json"]
            members = {str(m["article_id"]) for m in inp.get("members") or []}
            if len(members) < 2 or str(inp.get("item_id")) in frozen_ids or members & frozen_arts:
                continue
            out.append(r)
        return out

    freeze.load_rows = load_disjoint  # type: ignore[assignment]
    freeze.HERE = DEV_DIR
    freeze.WORK = DEV_DIR / "work"
    core.EVENT_NEWS_TOTAL = DEV_TOTAL
    return freeze.main()


if __name__ == "__main__":
    raise SystemExit(main())
