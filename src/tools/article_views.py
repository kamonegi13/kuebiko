"""段階的記事ビュー整形層 (L0 / 有界 L1 / L2, WF-1-03 / H-7・M-4・M-5・R-2)。

切断処理は ``src.tools.text_budget`` へ委譲し、本モジュールは整形と ``DataBlock`` 生成のみを担う。
- L0 (割当・俯瞰専用): ``<ref: N>`` を使用し、引用用 ``[N]`` は一切出力しない (R-2)。
- L1 (引用要約プール): 総予算と 1 件上限を必須明示し、薄い/空要約は除外して連番再付番 (H-7・M-4)。
- L2 (引用本文プール): 段落境界または優先段落抽出で無害化 ``DataBlock`` を生成する。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from src.tools.citation_contract import (
    MIN_SUBSTANTIVE_CHARS,
    DataBlock,
    sanitize_untrusted_text,
)
from src.tools.text_budget import (
    InputBudget,
    cut_at_paragraph,
    cut_at_sentence,
    cut_at_sentence_with_report,
    extract_priority_paragraphs,
)


@dataclass(frozen=True)
class ArticleViewInput:
    """記事ビュー整形への正規化済み入力 (anchor_ts は event_time.py 由来)。"""

    article_id: str
    title: str
    summary: str = ""
    body: str = ""
    anchor_ts: str = ""
    importance: str = ""
    source: str = ""
    tags: tuple[str, ...] = ()


def _one_line(text: str) -> str:
    return " ".join((text or "").split())


def render_l0_list(
    step: str,
    articles: Sequence[ArticleViewInput],
    *,
    max_line_chars: int = 180,
    summary_chars: int = 120,
    max_tags: int = 8,
) -> tuple[tuple[DataBlock, ...], InputBudget]:
    """割当・俯瞰専用 L0 ビュー (<ref: N> 固定、[N] 非出力) を DataBlock 列で返す。"""
    blocks: list[DataBlock] = []
    orig_chars = 0
    emitted_chars = 0
    truncated = 0

    for idx, art in enumerate(articles, start=1):
        title_s = _one_line(art.title)
        sum_s = _one_line(art.summary)
        orig_chars += len(title_s) + len(sum_s)

        meta_parts = [p for p in (art.anchor_ts[:10], art.importance, art.source) if p]
        meta = f" ({' / '.join(meta_parts)})" if meta_parts else ""
        tags_s = f" #{' #'.join(art.tags[:max_tags])}" if art.tags else ""
        short_sum, sum_cut = cut_at_sentence_with_report(sum_s, summary_chars)
        safe_title = sanitize_untrusted_text(title_s)
        safe_sum = sanitize_untrusted_text(short_sum)
        body_part = f" — {safe_sum}" if safe_sum else ""
        raw_line = f"<ref: {idx}>{meta} {safe_title}{tags_s}{body_part}"
        if len(raw_line) > max_line_chars:
            raw_line = cut_at_sentence(raw_line, max_line_chars)
            sum_cut = True
        if sum_cut:
            truncated += 1
        emitted_chars += len(raw_line)
        blocks.append(
            DataBlock(
                label="",
                raw_text=raw_line,
                is_untrusted=False,
                citation_index=None,
                article_id=art.article_id,
                view_level="L0",
            )
        )

    budget = InputBudget(
        step=step,
        total_items=len(articles),
        included_items=len(blocks),
        omitted_items=len(articles) - len(blocks),
        original_chars=orig_chars,
        emitted_chars=emitted_chars,
        truncated_items=truncated,
    )
    return tuple(blocks), budget


def _build_citation_header(index: int, art: ArticleViewInput) -> str:
    meta_parts = [p for p in (art.anchor_ts[:10], art.source, art.importance) if p]
    meta = f" ({' / '.join(meta_parts)})" if meta_parts else ""
    safe_title = sanitize_untrusted_text(_one_line(art.title))
    return f"[{index}] {safe_title}{meta}"


def render_l1_citation_pool(
    step: str,
    articles: Sequence[ArticleViewInput],
    *,
    total_budget_chars: int,
    per_item_max_chars: int,
    min_substantive_chars: int = MIN_SUBSTANTIVE_CHARS,
) -> tuple[tuple[DataBlock, ...], InputBudget]:
    """有界 L1 引用要約プール ([1]..[K]) を生成する (薄い記事は事前除外して連番再付番)。"""
    blocks: list[DataBlock] = []
    orig_chars = 0
    emitted_chars = 0
    truncated = 0

    for art in articles:
        raw_sum = (art.summary or "").strip()
        orig_chars += len(raw_sum) + len(art.title)
        if len(raw_sum) < min_substantive_chars:
            continue

        remaining = total_budget_chars - emitted_chars
        next_idx = len(blocks) + 1
        header = _build_citation_header(next_idx, art)
        avail_for_body = min(per_item_max_chars, remaining - len(header) - 1)
        if avail_for_body < min_substantive_chars:
            break

        clipped, was_cut = cut_at_sentence_with_report(raw_sum, avail_for_body)
        if len(clipped.strip()) < min_substantive_chars:
            continue
        if was_cut:
            truncated += 1
        emitted_chars += len(header) + 1 + len(clipped)
        blocks.append(
            DataBlock(
                label=header,
                raw_text=clipped,
                is_untrusted=True,
                citation_index=next_idx,
                article_id=art.article_id,
                view_level="L1",
            )
        )

    budget = InputBudget(
        step=step,
        total_items=len(articles),
        included_items=len(blocks),
        omitted_items=len(articles) - len(blocks),
        original_chars=orig_chars,
        emitted_chars=emitted_chars,
        truncated_items=truncated,
    )
    return tuple(blocks), budget


def render_l2_citation_pool(
    step: str,
    articles: Sequence[ArticleViewInput],
    *,
    total_budget_chars: int,
    per_item_max_chars: int,
    use_priority_paragraphs: bool = False,
    min_substantive_chars: int = MIN_SUBSTANTIVE_CHARS,
) -> tuple[tuple[DataBlock, ...], InputBudget]:
    """有界 L2 引用本文プール ([1]..[K]) を段落境界または優先段落抽出で生成する。"""
    blocks: list[DataBlock] = []
    orig_chars = 0
    emitted_chars = 0
    truncated = 0

    for art in articles:
        raw_text = (art.body or "").strip() or (art.summary or "").strip()
        orig_chars += len(raw_text) + len(art.title)
        if len(raw_text) < min_substantive_chars:
            continue

        remaining = total_budget_chars - emitted_chars
        next_idx = len(blocks) + 1
        header = _build_citation_header(next_idx, art)
        avail_for_body = min(per_item_max_chars, remaining - len(header) - 1)
        if avail_for_body < min_substantive_chars:
            break

        if use_priority_paragraphs:
            clipped, was_cut, _used_marker = extract_priority_paragraphs(
                raw_text, avail_for_body, title=art.title
            )
        else:
            clipped, was_cut = cut_at_paragraph(raw_text, avail_for_body)
        if len(clipped.strip()) < min_substantive_chars:
            continue
        if was_cut:
            truncated += 1
        emitted_chars += len(header) + 1 + len(clipped)
        blocks.append(
            DataBlock(
                label=header,
                raw_text=clipped,
                is_untrusted=True,
                citation_index=next_idx,
                article_id=art.article_id,
                view_level="L2",
            )
        )

    budget = InputBudget(
        step=step,
        total_items=len(articles),
        included_items=len(blocks),
        omitted_items=len(articles) - len(blocks),
        original_chars=orig_chars,
        emitted_chars=emitted_chars,
        truncated_items=truncated,
    )
    return tuple(blocks), budget


__all__ = [
    "ArticleViewInput",
    "render_l0_list",
    "render_l1_citation_pool",
    "render_l2_citation_pool",
]
