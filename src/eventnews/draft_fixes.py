# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""事象ニュースの下書きの決定論の直し (``EVENTNEWS_DRAFT_FIXES``、2026-11-27)。

docs/eventnews_error_reduction.md §2 の 1・2。生成の後 (行の重複を畳んだ後) に当てる。

1. **「1 媒体のみ」の節を消す**: 報じた媒体の数はコードが構成記事から数えられる事実で、LLM に書かせると誤る
   (8 件超の事象 24 案で 4 回中 3 回が誤り、複数の媒体が報じていた)。「〜とされるが、この点は 1 媒体のみが報じている」
   → 「〜とされる」。留保 (とされる・と報じられている) は残す。独立した文「これは 1 媒体のみの報道である。」は文ごと消す
2. **標準時の期間の「夏時間」を直す**: 日付が 11〜2 月の行で「中央欧州夏時間」「米東部夏時間」等を「中央欧州時間」
   「米東部時間」にする (24 案で 2 回、11 月の CET・ET を夏時間と書いた)

- ``0`` (コードの既定): 何もしない / ``shadow``: 直す件数をログ ``eventnews_draft_fixes`` に出すだけ / ``1``: 直す
"""

from __future__ import annotations

import os
import re
from typing import Any

from src.eventnews.list_dedup import LIST_FIELDS
from src.eventnews.models import EventNewsDraft, FactItem
from src.logging_config import get_logger

_log = get_logger(__name__)

MODE_ENV = "EVENTNEWS_DRAFT_FIXES"
_ONE = r"(?:1|１|一)\s*(?:媒体|つの媒体|社)のみ(?:が報じている|が伝えている|の報道である|の報道)"
_CLAUSE = re.compile(r"が、\s*(?:ただし)?\s*(?:この点は|これは|この情報は)?\s*" + _ONE)
_SENTENCE = re.compile(
    r"(?:^|(?<=。))\s*(?:ただし)?\s*(?:この点は|これは|この情報は)\s*" + _ONE + r"。?"
)
_DST = re.compile(r"(中央欧州|欧州中部|米国?東部|米国?中部|米国?山岳部|米国?太平洋|英国)夏時間")
_WINTER_MONTH = re.compile(r"(?<!\d)(?:11|12|1|2)\s*月")


def mode() -> str:
    v = os.environ.get(MODE_ENV, "0").strip().lower()
    return v if v in ("shadow", "1") else "0"


def fix_text(text: str) -> tuple[str, dict[str, int]]:
    """1 行の直し。(直した文, 型ごとの件数)。"""
    counts: dict[str, int] = {}
    out, n = _CLAUSE.subn("", text)
    out, m = _SENTENCE.subn("", out)
    if n + m:
        counts["single_source"] = n + m
    if _WINTER_MONTH.search(out):
        out, k = _DST.subn(r"\1時間", out)
        if k:
            counts["dst"] = k
    return out.strip(), counts


def _fix_item(item: Any, total: dict[str, int]) -> Any:
    text = item.text if isinstance(item, FactItem) else str(item)
    fixed, counts = fix_text(text)
    for key, value in counts.items():
        total[key] = total.get(key, 0) + value
    if not counts or not fixed:
        return item
    return item.model_copy(update={"text": fixed}) if isinstance(item, FactItem) else fixed


def apply_draft_fixes(draft: EventNewsDraft) -> tuple[EventNewsDraft, dict[str, int]]:
    """旗に従って下書きを直す。shadow / 0 では draft を変えない (件数だけ数える)。"""
    m = mode()
    if m == "0":
        return draft, {}
    total: dict[str, int] = {}
    update = {f: [_fix_item(i, total) for i in getattr(draft, f)] for f in LIST_FIELDS}
    heads: dict[str, str] = {}
    for field in ("headline", "bluf"):
        fixed, counts = fix_text(getattr(draft, field))
        heads[field] = fixed or getattr(draft, field)
        for key, value in counts.items():
            total[key] = total.get(key, 0) + value
    if total:
        _log.info("eventnews_draft_fixes", mode=m, **total)
    if m != "1" or not total:
        return draft, total
    return draft.model_copy(update={**update, **heads}), total


__all__ = ["MODE_ENV", "apply_draft_fixes", "fix_text", "mode"]
