"""構造を見た本文の抜粋関数 (IS-03 / M14)。

本文が ``cap`` を超えるとき、先頭切りだけで末尾の更新・訂正・CVE・固有名・否定表現を
落とさないように段落単位で選抜し、元の順に並べて ``(中略)`` でつなぐ。
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from src.tools.text_budget import cut_at_sentence

OMISSION_MARK = "(中略)"
_HEAD_BUDGET_RATIO = 0.40
_UPDATE_PREFIX_RE = re.compile(
    r"^\s*(?:Update|Updated|Correction|追記|訂正|更新)\b",
    re.IGNORECASE,
)
_CVE_OR_NUMBER_RE = re.compile(r"CVE-\d{4}-\d{4,7}|\d+", re.IGNORECASE)
_NEGATION_RE = re.compile(
    r"(?:\bnot\b|\bno evidence\b|\bdenied\b|否定|確認されていない)",
    re.IGNORECASE,
)
_BLANK_LINE_SPLIT_RE = re.compile(r"\n\s*\n+")


def _split_paragraphs(text: str) -> tuple[list[str], str]:
    """段落 (空行区切り、無ければ改行区切り) と区切り文字を返す。"""
    paras = [p.strip() for p in _BLANK_LINE_SPLIT_RE.split(text) if p.strip()]
    if len(paras) > 1:
        return paras, "\n\n"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) > 1:
        return lines, "\n"
    return [text.strip()], "\n"


def _render_selected(paras: list[str], selected: set[int], sep: str) -> str:
    """選んだ段落を元の順で並べ、抜いた箇所に ``(中略)`` を挟む。"""
    ordered = sorted(selected)
    if not ordered:
        return ""
    parts: list[str] = []
    if ordered[0] > 0:
        parts.append(OMISSION_MARK)
    prev = ordered[0]
    parts.append(paras[prev])
    for idx in ordered[1:]:
        if idx > prev + 1:
            parts.append(OMISSION_MARK)
        parts.append(paras[idx])
        prev = idx
    if ordered[-1] < len(paras) - 1:
        parts.append(OMISSION_MARK)
    return sep.join(parts)


def _score_paragraph(para: str, keywords_lower: tuple[str, ...]) -> int:
    score = 0
    if _CVE_OR_NUMBER_RE.search(para):
        score += 2
    low = para.lower()
    if keywords_lower and any(kw in low for kw in keywords_lower):
        score += 3
    if _NEGATION_RE.search(para):
        score += 2
    return score


def _try_add(paras: list[str], selected: set[int], idx: int, sep: str, cap: int) -> bool:
    if idx in selected:
        return True
    candidate = selected | {idx}
    if len(_render_selected(paras, candidate, sep)) <= cap:
        selected.add(idx)
        return True
    return False


def select_excerpt(text: str, *, cap: int, keywords: Sequence[str] = ()) -> str:
    """``text`` を ``cap`` 字以内に構造抜粋して返す (IS-03)。

    - ``len(text) <= cap`` ならそのまま返す。
    - 必須候補: 先頭段落群 (``cap`` の 40% まで)、末尾段落 1 つ、更新/訂正で始まる段落。
    - 残りは CVE/数字 (+2)・keywords (+3)・否定 (+2) のスコア順に収まる範囲で追加。
    - 元の順で並べ、抜いた箇所に ``(中略)`` を挟む。1 段落が ``cap`` 超のときのみ文末で切る。
    """
    if cap <= 0:
        return ""
    if len(text) <= cap:
        return text

    paras, sep = _split_paragraphs(text)
    if len(paras) == 1:
        return cut_at_sentence(paras[0], cap).rstrip()

    selected: set[int] = set()
    head_budget = int(cap * _HEAD_BUDGET_RATIO)
    head_used = 0
    for idx, para in enumerate(paras):
        extra = len(para) + (len(sep) if selected else 0)
        if idx == 0 or head_used + extra <= head_budget:
            if _try_add(paras, selected, idx, sep, cap):
                head_used += extra
            else:
                break
        else:
            break

    # 末尾の段落 1 つ
    _try_add(paras, selected, len(paras) - 1, sep, cap)

    # 更新・訂正で始まる段落
    for idx, para in enumerate(paras):
        if _UPDATE_PREFIX_RE.match(para):
            _try_add(paras, selected, idx, sep, cap)

    # 残りの段落をスコア順 (同点は元の順) で追加
    kw_lower = tuple(k.strip().lower() for k in keywords if k and k.strip())
    remaining = [i for i in range(len(paras)) if i not in selected]
    remaining.sort(key=lambda i: (-_score_paragraph(paras[i], kw_lower), i))
    for idx in remaining:
        _try_add(paras, selected, idx, sep, cap)

    if not selected:
        # 先頭段落 1 つだけで cap を超える場合のみ文の境界で切る
        return cut_at_sentence(paras[0], cap).rstrip()

    result = _render_selected(paras, selected, sep)
    if len(result) > cap:
        return cut_at_sentence(result, cap).rstrip()
    return result


__all__ = ["OMISSION_MARK", "select_excerpt"]
