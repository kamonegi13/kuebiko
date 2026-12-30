"""プロンプト外部データの無害化・引用ソース・根拠テキスト自動導出契約 (WF-1-02 / H-2・H-12)。

Slot 2・Slot 3 へ投入するすべての外部記事および前段 LLM 出力を ``DataBlock`` で表現し、
``IndexedSource``（引用用 1-based ``[N]``）と ``EvidenceText``（KB 対象全 6 ステップ必須の
番号なし元記事根拠）を同一オブジェクトから自動導出する。KB 由来テキストは一切混入させない。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

END_DATA_MARKER = "<!-- END_DATA -->"
MIN_SUBSTANTIVE_CHARS = 20

_LINE_SPOOF_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<tok>\[\d+\]|#{2,6}(?=\s|$)|-{3,}(?=\s*$)|<ref:\s*\d+>)",
    re.MULTILINE | re.IGNORECASE,
)
_CONTROL_TOKEN_RE = re.compile(
    r"<!--\s*END_DATA\s*-->|\[task:|<start_of_turn>|<end_of_turn>|<bos>|<eos>|<\|[^|>]{1,40}\|>",
    re.IGNORECASE,
)
_BRACKET_INT_RE = re.compile(r"^\[?(\d+)\]?$")


@dataclass(frozen=True)
class DataBlock:
    """Slot 2 / Slot 3 へ投入する外部データ・前段 LLM 出力の単一単位 (H-2)。"""

    label: str
    raw_text: str
    is_untrusted: bool = True
    citation_index: int | None = None
    article_id: str = ""
    view_level: Literal["L0", "L1", "L2", "RAW"] = "RAW"


@dataclass(frozen=True)
class IndexedSource:
    """引用番号 [1]..[K] を持つ接地母体 (DataBlock から自動導出・sanitize 後・KB 非含有)。"""

    index: int
    article_id: str
    view_level: Literal["L1", "L2"]
    shown_text: str


@dataclass(frozen=True)
class EvidenceText:
    """番号なし KB 対象ステップ用の元記事根拠テキスト (sanitize 後・KB 非含有、H-12)。"""

    article_id: str
    shown_text: str


def _neutralize_control(match: re.Match[str]) -> str:
    raw = match.group(0)
    return raw.replace("<", "＜").replace(">", "＞").replace("[", "［").replace("]", "］")


def sanitize_untrusted_text(text: str) -> str:
    """行頭 [N]/##/---/<ref: N>、END_DATA_MARKER、[task:、チャット制御トークンを無害化する。"""
    if not text:
        return ""
    step1 = _CONTROL_TOKEN_RE.sub(_neutralize_control, text)

    def _escape_line_head(m: re.Match[str]) -> str:
        indent = m.group("indent")
        tok = m.group("tok")
        if tok.startswith("["):
            return f"{indent}（{tok[1:-1]}）"
        if tok.startswith("#"):
            return f"{indent}＼{tok}"
        if tok.startswith("-"):
            return f"{indent}―"
        return f"{indent}＜{tok[1:-1]}＞"

    return _LINE_SPOOF_RE.sub(_escape_line_head, step1)


def render_block_text(block: DataBlock) -> str:
    """DataBlock の本文を is_untrusted に応じて無害化して返す。"""
    return sanitize_untrusted_text(block.raw_text) if block.is_untrusted else block.raw_text


def derive_sources_and_evidence(
    blocks: Sequence[DataBlock],
) -> tuple[tuple[IndexedSource, ...], tuple[EvidenceText, ...]]:
    """DataBlock 列から IndexedSource と EvidenceText を自動導出する (KB 非含有を構造保証)。"""
    sources: list[IndexedSource] = []
    evidences: list[EvidenceText] = []
    for block in blocks:
        shown = render_block_text(block)
        if block.citation_index is not None and block.view_level in ("L1", "L2"):
            sources.append(
                IndexedSource(
                    index=block.citation_index,
                    article_id=block.article_id,
                    view_level=block.view_level,
                    shown_text=shown,
                )
            )
        if shown.strip() and (block.article_id or block.is_untrusted):
            evidences.append(EvidenceText(article_id=block.article_id, shown_text=shown))
    return tuple(sources), tuple(evidences)


def assert_substantive_citation_pool(sources: Sequence[IndexedSource]) -> None:
    """引用ソース群の連番・実質本文長を検査する (呼び出し側バグ検知用、M-4)。"""
    seen: set[int] = set()
    for expected_idx, src in enumerate(sources, start=1):
        if src.index != expected_idx or src.index in seen:
            raise ValueError(
                f"citation indices must be contiguous 1-based; "
                f"expected {expected_idx}, got {src.index}"
            )
        seen.add(src.index)
        if len(src.shown_text.strip()) < MIN_SUBSTANTIVE_CHARS:
            raise ValueError(
                f"citation source [{src.index}] is too thin ({len(src.shown_text.strip())} chars)"
            )


def resolve_citation_index(
    raw_ref: int | str,
    sources: Sequence[IndexedSource],
    *,
    min_prefix_chars: int = 16,
) -> IndexedSource | None:
    """1-based 番号・article_id 完全一致・一意前方一致で引用先を解決する (M-11)。"""
    if isinstance(raw_ref, bool):
        return None
    if isinstance(raw_ref, int):
        for src in sources:
            if src.index == raw_ref:
                return src
        return None

    ref = raw_ref.strip()
    if not ref:
        return None

    m = _BRACKET_INT_RE.match(ref)
    if m is not None:
        idx = int(m.group(1))
        for src in sources:
            if src.index == idx:
                return src
        return None

    for src in sources:
        if src.article_id and src.article_id == ref:
            return src

    if len(ref) >= min_prefix_chars:
        matches = [src for src in sources if src.article_id and src.article_id.startswith(ref)]
        if len(matches) == 1:
            return matches[0]
    return None


__all__ = [
    "END_DATA_MARKER",
    "MIN_SUBSTANTIVE_CHARS",
    "DataBlock",
    "EvidenceText",
    "IndexedSource",
    "assert_substantive_citation_pool",
    "derive_sources_and_evidence",
    "render_block_text",
    "resolve_citation_index",
    "sanitize_untrusted_text",
]
