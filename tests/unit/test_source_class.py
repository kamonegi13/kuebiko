"""JB-08: src.ui.services.source_class の 9 分類テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.storage.records import SourceFetchHealth
from src.ui.services.source_class import classify_source
from src.vocab.registry import get_vocabulary

_NOW = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)


def _health(**kw: object) -> SourceFetchHealth:
    base: dict[str, object] = {
        "source_key": "https://example.test/feed",
        "name": "Example",
        "last_ok_at": _NOW - timedelta(hours=1),
        "consecutive_failures": 0,
        "last_article_count": 5,
        "items_offered": 5,
        "items_distinct": 5,
        "newest_item_at": _NOW - timedelta(days=2),
        "last_http_status": 200,
    }
    base.update(kw)
    return SourceFetchHealth.model_validate(base)


def test_each_class() -> None:
    """JB-08 の 9 分類すべてと優先順位を固定する。"""
    # 1. ok: 直近 30 日に保存あり
    assert classify_source(_health(), _NOW - timedelta(days=5), 0, now=_NOW) == "ok"

    # 2. blocked: HTTP 401/403/429 かつ失敗 3 以上
    assert (
        classify_source(
            _health(consecutive_failures=3, last_http_status=403),
            None,
            0,
            now=_NOW,
        )
        == "blocked"
    )

    # 3. fetch_error: 失敗 3 以上 (その他ステータス)
    assert (
        classify_source(
            _health(consecutive_failures=3, last_http_status=500),
            None,
            0,
            now=_NOW,
        )
        == "fetch_error"
    )

    # 4. parser: 成功だが offered=0
    assert (
        classify_source(
            _health(items_offered=0, items_distinct=0),
            None,
            0,
            now=_NOW,
        )
        == "parser"
    )

    # 5. url_collapse: offered > distinct
    assert (
        classify_source(
            _health(items_offered=10, items_distinct=1),
            None,
            0,
            now=_NOW,
        )
        == "url_collapse"
    )

    # 6. dead: newest が 90 日超
    assert (
        classify_source(
            _health(newest_item_at=_NOW - timedelta(days=100)),
            None,
            0,
            now=_NOW,
        )
        == "dead"
    )

    # 7. quiet: newest が 30 日超 90 日以内
    assert (
        classify_source(
            _health(newest_item_at=_NOW - timedelta(days=45)),
            None,
            0,
            now=_NOW,
        )
        == "quiet"
    )

    # 8. filtered: 落選が 1 件以上
    assert (
        classify_source(
            _health(newest_item_at=_NOW - timedelta(days=2)),
            None,
            3,
            now=_NOW,
        )
        == "filtered"
    )

    # 9. no_yield: いずれにも該当しない
    assert (
        classify_source(
            _health(newest_item_at=_NOW - timedelta(days=2)),
            None,
            0,
            now=_NOW,
        )
        == "no_yield"
    )

    # 語彙登録の確認
    vocab = get_vocabulary("source_health_class")
    assert vocab is not None
    assert set(vocab.values()) == {
        "ok",
        "blocked",
        "fetch_error",
        "parser",
        "url_collapse",
        "dead",
        "quiet",
        "filtered",
        "no_yield",
    }
