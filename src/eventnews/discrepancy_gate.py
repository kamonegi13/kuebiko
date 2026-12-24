"""eventnews-v8 の相違の行 (``DiscrepancyV8``) の関門 (設計 §3.1)。LLM は呼ばない・純粋関数。

conflict の行の違反:
1. ``same_index``: source_a == source_b、どちらかが 0・範囲外 (単一記事の事象の conflict は必ずこれ)
2. ``same_outlet``: 両側の記事の媒体 (見出しの媒体名を正規化) が同じ — 同じ媒体の第一報と続報の
   食い違いは相違ではなく続報 (facts の側。11-28 利用者判断)
3. ``anchor_length`` / ``anchor_a_not_found`` / ``anchor_b_not_found``: 各 anchor が 20〜120 字で、
   その側の記事の見せた本文に逐語で在る (``fact_anchor._anchor_found`` を再利用)
4. ``number_unsupported``: text の数値が a ∪ b の本文に無い

記録だけ (``note:``、落とさない): ``note:anchor_b_in_a`` = b 側の anchor が a の記事にも在る
(同じ記事に両方の記述 = 作り出した相違の兆候)。

absence の行の違反: ``absence_sources`` (source_a / source_b が 0 でない)・``absence_anchor_b``
(anchor_b が空でない)・``anchor_length`` / ``anchor_a_not_found`` (anchor_a がどの本文にも無い)。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping

from src.assessment.evidence_verify import normalize_for_match
from src.eventnews.fact_anchor import (
    ANCHOR_MAX_CHARS,
    ANCHOR_MIN_CHARS,
    _anchor_found,
    unsupported_numbers,
)
from src.eventnews.v8_rows import DiscrepancyV8

_OUTLET_NOISE = re.compile(r"[\s\-_|:・.,'’\"]+")


def normalize_outlet(name: str) -> str:
    """媒体名の比較用の正規化 (NFKC・小文字・空白と区切り記号を除く)。"""
    return _OUTLET_NOISE.sub("", unicodedata.normalize("NFKC", name or "").lower())


def _anchor_len_ok(
    anchor: str,
    *,
    min_anchor: int = ANCHOR_MIN_CHARS,
    max_anchor: int = ANCHOR_MAX_CHARS,
) -> bool:
    return min_anchor <= len(anchor.strip()) <= max_anchor


def _absence_findings(
    row: DiscrepancyV8,
    texts: Mapping[int, str],
    *,
    min_anchor: int = ANCHOR_MIN_CHARS,
    max_anchor: int = ANCHOR_MAX_CHARS,
) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if row.source_a != 0 or row.source_b != 0:
        out.append(("absence_sources", ""))
    if row.anchor_b.strip():
        out.append(("absence_anchor_b", ""))
    if not _anchor_len_ok(row.anchor_a, min_anchor=min_anchor, max_anchor=max_anchor):
        out.append(("anchor_length", "a"))
    elif not _anchor_found(row.anchor_a.strip(), 0, texts):
        out.append(("anchor_a_not_found", ""))
    return out


def discrepancy_findings(
    row: DiscrepancyV8,
    texts: Mapping[int, str],
    outlets: Mapping[int, str],
    *,
    min_anchor: int = ANCHOR_MIN_CHARS,
    max_anchor: int = ANCHOR_MAX_CHARS,
) -> list[tuple[str, str]]:
    """1 行の相違の違反 (kind, detail)。``outlets`` = [N] → 媒体名 (見出しの括弧の中)。"""
    if row.kind == "absence":
        return _absence_findings(row, texts, min_anchor=min_anchor, max_anchor=max_anchor)
    a, b = row.source_a, row.source_b
    if a == b or a not in texts or b not in texts:
        return [("same_index", "")]
    out: list[tuple[str, str]] = []
    if normalize_outlet(outlets.get(a, "")) == normalize_outlet(outlets.get(b, "")):
        out.append(("same_outlet", ""))
    for side, anchor, idx in (("a", row.anchor_a, a), ("b", row.anchor_b, b)):
        if not _anchor_len_ok(anchor, min_anchor=min_anchor, max_anchor=max_anchor):
            out.append(("anchor_length", side))
        elif not _anchor_found(anchor.strip(), idx, texts):
            out.append((f"anchor_{side}_not_found", ""))
    if unsupported_numbers(row.text, texts[a] + "\n" + texts[b]):
        out.append(("number_unsupported", ""))
    needle = normalize_for_match(row.anchor_b)
    if needle and needle in normalize_for_match(texts[a]):
        out.append(("note:anchor_b_in_a", ""))
    return out
