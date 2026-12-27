"""事象ニュースの出典番号の並び順 (CT-16)。

生成時の選抜順 (``source_ids``) を先頭に置き、後から加わった構成記事を参加順で後ろに
続ける。構成記事から抜けた id も配列に残して欠番を保つことで、本文中の ``[N]`` が
別の記事を指し直すことを防ぐ。
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Any


def citation_order(source_ids: Sequence[str], member_ids: Sequence[str]) -> list[str]:
    """表示の番号の順。生成時の順を先に、後から加わった記事を参加順で続ける。

    ``source_ids`` が空 (古い版) なら ``member_ids`` のまま。今は構成記事でない id も
    番号を保つ。
    """
    if not source_ids:
        return list(member_ids)
    seen: set[str] = set()
    ordered: list[str] = []
    for aid in source_ids:
        if aid not in seen:
            seen.add(aid)
            ordered.append(aid)
    for aid in member_ids:
        if aid not in seen:
            seen.add(aid)
            ordered.append(aid)
    return ordered


def present_citation_indices(
    source_ids: Sequence[str], member_ids: Sequence[str]
) -> tuple[list[str], set[int]]:
    """``citation_order`` と、現在も構成記事に残っている 1 始まり番号の集合を返す。"""
    ordered = citation_order(source_ids, member_ids)
    member_set = set(member_ids)
    present = {i for i, aid in enumerate(ordered, start=1) if aid in member_set}
    return ordered, present


def clear_removed_source_indices(
    rows: Sequence[Any], valid_indices: Collection[int]
) -> list[Any]:
    """抜けた構成記事の番号を指す行の ``source_index`` を 0 (番号なし) に落とす。"""
    out: list[Any] = []
    for row in rows:
        if isinstance(row, dict):
            idx = row.get("source_index")
            if isinstance(idx, int) and idx > 0 and idx not in valid_indices:
                out.append({**row, "source_index": 0})
                continue
        out.append(row)
    return out
