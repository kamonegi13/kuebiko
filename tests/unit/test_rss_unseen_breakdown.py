"""rss_unseen_breakdown: 純関数と、選抜結果が不変であることの固定。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

from src.tools.article_model import Article
from src.tools.direct_rss_source import DirectRssSource
from src.tools.rss_unseen_breakdown import compute_unseen_breakdown

NOW = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)


def _a(feed: str, slug: str, hours_ago: float | None) -> Article:
    fields: dict[str, Any] = {
        "id": f"rss:{feed}:{slug}",
        "title": f"{feed} {slug}",
        "url": f"https://{feed}.example/{slug}",
        "summary_html": "",
        "published": NOW - timedelta(hours=hours_ago) if hours_ago is not None else None,
        "feed_title": feed,
        "feed_url": f"https://{feed}.example/feed.xml",
    }
    # 公開日なしの防御経路を試すため検証を通さず作る
    return Article.model_construct(**fields)


def test_histogram_buckets_and_unknown() -> None:
    by_feed = {
        "a": [_a("a", "1", 1), _a("a", "2", 10), _a("a", "3", None)],
        "b": [_a("b", "1", 48), _a("b", "2", 100), _a("b", "3", 200)],
    }
    r = compute_unseen_breakdown(by_feed, [by_feed["a"][0]], per_feed_limit=3, now=NOW)
    assert r.unseen_by_age == {
        "lt_6h": 1,
        "6_24h": 1,
        "1_3d": 1,
        "3_7d": 1,
        "gt_7d": 1,
        "unknown": 1,
    }
    assert r.selected_by_age["lt_6h"] == 1
    assert sum(r.selected_by_age.values()) == 1


def test_top_feeds_sorted_and_limited_with_oldest_age() -> None:
    by_feed = {
        "a": [_a("a", "1", 2)],
        "b": [_a("b", "1", 5), _a("b", "2", 30)],
        "c": [_a("c", "1", None)],
    }
    r = compute_unseen_breakdown(by_feed, [], per_feed_limit=2, now=NOW, top_n=2)
    assert [e.feed for e in r.top_feeds] == ["b", "a"]
    assert r.top_feeds[0].oldest_age_hours == 30.0
    assert r.feeds_at_per_feed_limit == 1


def test_all_unknown_feed_has_no_oldest_age() -> None:
    r = compute_unseen_breakdown({"c": [_a("c", "1", None)]}, [], per_feed_limit=9, now=NOW)
    assert r.top_feeds[0].oldest_age_hours is None


def _pool() -> list[Article]:
    return [_a(f"f{i}", f"s{j}", 1 + j + i * 0.1) for i in range(6) for j in range(3)]


def _source() -> DirectRssSource:
    return DirectRssSource(feeds=[], seen_hash_filter=lambda h: frozenset())


def test_selection_unchanged_by_breakdown_failure() -> None:
    normal, stats1 = _source()._select_unseen_fair(_pool(), 5, now=NOW, order_mode="name")
    with patch(
        "src.tools.direct_rss_source.compute_unseen_breakdown", side_effect=RuntimeError("x")
    ):
        failed, stats2 = _source()._select_unseen_fair(_pool(), 5, now=NOW, order_mode="name")
    assert [a.id for a in normal] == [a.id for a in failed]
    assert stats1 == stats2


def test_breakdown_event_has_no_url_or_title() -> None:
    with patch("src.tools.direct_rss_source._log") as log:
        _source()._select_unseen_fair(_pool(), 5, now=NOW, order_mode="name")
    calls = [c for c in log.info.call_args_list if c.args[0] == "rss_unseen_breakdown"]
    assert len(calls) == 1
    text = repr(calls[0])
    assert "http" not in text
    assert "example" not in text
    assert calls[0].kwargs["selected_total"] == 5


def test_breakdown_failure_logs_warning_and_continues() -> None:
    with (
        patch("src.tools.direct_rss_source.compute_unseen_breakdown", side_effect=ValueError("x")),
        patch("src.tools.direct_rss_source._log") as log,
    ):
        selected, _ = _source()._select_unseen_fair(_pool(), 5, now=NOW, order_mode="name")
    assert len(selected) == 5
    assert log.warning.call_args.args[0] == "rss_unseen_breakdown_failed"
