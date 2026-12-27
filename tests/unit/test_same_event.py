"""同一事象ヘルパ (src/eventnews/same_event.py) の単体テスト (M9a)。"""

from __future__ import annotations

from src.eventnews.same_event import cap_per_event, count_events, victims_conflict


def test_conflict_requires_both_sides() -> None:
    """片方でも被害組織が空なら食い違いとは判定しない。"""
    assert victims_conflict([], ["Acme Corp"]) is False
    assert victims_conflict(["Acme Corp"], []) is False
    assert victims_conflict([], []) is False
    assert victims_conflict(["Acme Corp"], ["Globex Inc"]) is True


def test_containment_is_not_conflict() -> None:
    """短い側が 4 文字以上の部分文字列一致は重なりとみなし、食い違いにしない。"""
    assert victims_conflict(["Acme"], ["Acme Healthcare Group"]) is False
    assert victims_conflict(["Acme Healthcare Group"], ["Acme"]) is False
    # 3 文字以下の短い文字列は部分文字列一致を許さない
    assert victims_conflict(["abc"], ["abcdefg"]) is True


def test_count_events_groups_by_root_and_falls_back_to_article_id() -> None:
    roots = {"a1": "ev-1", "a2": "ev-1", "a3": "ev-2"}
    assert count_events(["a1", "a2", "a3", "a4"], roots) == 3
    assert count_events([], roots) == 0


def test_cap_per_event_keeps_distinct_sources() -> None:
    """同一事象の上限内で、同じ媒体の重複より未出の別媒体を優先して残す。"""
    rows = [
        {"id": "a1", "src": "FeedA"},
        {"id": "a2", "src": "FeedA"},
        {"id": "a3", "src": "FeedB"},
        {"id": "b1", "src": "FeedA"},
        {"id": "a4", "src": "FeedC"},
    ]
    roots = {"a1": "ev-1", "a2": "ev-1", "a3": "ev-1", "a4": "ev-1", "b1": "ev-2"}

    kept = cap_per_event(
        rows,
        roots,
        per_event=2,
        article_id=lambda r: r["id"],
        source=lambda r: r["src"],
    )
    # ev-1 からは FeedA(a1) と FeedB(a3) を選び、a2(FeedA重複)・a4(枠外) を落とす。順序保持。
    assert [r["id"] for r in kept] == ["a1", "a3", "b1"]


def test_cap_per_event_fills_remaining_slots_when_sources_repeat() -> None:
    rows = [
        {"id": "a1", "src": "FeedA"},
        {"id": "a2", "src": "FeedA"},
        {"id": "a3", "src": "FeedA"},
    ]
    roots = {"a1": "ev-1", "a2": "ev-1", "a3": "ev-1"}

    kept = cap_per_event(
        rows,
        roots,
        per_event=2,
        article_id=lambda r: r["id"],
        source=lambda r: r["src"],
    )
    assert [r["id"] for r in kept] == ["a1", "a2"]
