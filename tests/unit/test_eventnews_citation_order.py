"""事象ニュースの出典番号並び順 (`citation_order`, CT-16) のテスト。"""

from __future__ import annotations

from src.eventnews.citation_order import (
    citation_order,
    clear_removed_source_indices,
    present_citation_indices,
)


def test_generation_order_comes_first() -> None:
    """生成時の順 (source_ids) が参加順 (member_ids) より優先される。"""
    order = citation_order(source_ids=["a2", "a1"], member_ids=["a1", "a2"])
    assert order == ["a2", "a1"]


def test_later_members_are_appended() -> None:
    """生成後に参加した記事は source_ids の後ろに参加順で続く。"""
    order = citation_order(source_ids=["a2", "a1"], member_ids=["a1", "a2", "a3", "a4"])
    assert order == ["a2", "a1", "a3", "a4"]


def test_empty_source_ids_keeps_member_order() -> None:
    """source_ids が空 (古い版) なら member_ids の順をそのまま返す。"""
    order = citation_order(source_ids=[], member_ids=["a1", "a2", "a3"])
    assert order == ["a1", "a2", "a3"]


def test_removed_member_leaves_a_gap() -> None:
    """構成記事から抜けた id も配列に残り、後続の番号がずれない。"""
    ordered, present = present_citation_indices(
        source_ids=["a1", "a2", "a3"],
        member_ids=["a1", "a3"],
    )
    assert ordered == ["a1", "a2", "a3"]
    assert present == {1, 3}

    rows = [
        {"text": "keep", "source_index": 1},
        {"text": "removed", "source_index": 2},
        {"text": "keep3", "source_index": 3},
    ]
    cleaned = clear_removed_source_indices(rows, present)
    assert [r["source_index"] for r in cleaned] == [1, 0, 3]
