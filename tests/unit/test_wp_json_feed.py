"""WordPress REST API の投稿一覧を feed の entry に変換する (Jamestown 型の購読)。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from src.tools.direct_rss_source import FeedDef, _entry_to_article
from src.tools.wp_json_feed import looks_like_json, wp_json_entries

_POST = {
    "id": 101,
    "date_gmt": "2026-12-17T09:30:00",
    "guid": {"rendered": "https://example.org/?p=101"},
    "link": "https://example.org/2026/post-a/",
    "title": {"rendered": "China &amp; Taiwan: a <em>brief</em>"},
    "excerpt": {"rendered": "<p>excerpt</p>"},
    "content": {"rendered": "<p>full body</p>"},
}


def _body(*posts: dict[str, object]) -> bytes:
    return json.dumps(list(posts)).encode()


def test_converts_post_to_entry_with_full_content_and_utc_date() -> None:
    entries = wp_json_entries(_body(_POST))
    assert entries is not None
    e = entries[0]
    assert e["link"] == "https://example.org/2026/post-a/"
    assert e["title"] == "China & Taiwan: a brief"
    assert e["summary"] == "<p>full body</p>"
    assert e["id"] == "https://example.org/?p=101"
    assert tuple(e["published_parsed"])[:6] == (2026, 12, 17, 9, 30, 0)


def test_falls_back_to_excerpt_when_content_is_missing() -> None:
    post = {k: v for k, v in _POST.items() if k != "content"}
    entries = wp_json_entries(_body(post))
    assert entries is not None and entries[0]["summary"] == "<p>excerpt</p>"


def test_returns_none_for_non_wordpress_json_and_rss() -> None:
    assert wp_json_entries(b'{"error": "forbidden"}') is None
    assert wp_json_entries(b"[]") is None
    assert wp_json_entries(b'[{"x": 1}]') is None
    assert wp_json_entries(b"<?xml version='1.0'?><rss/>") is None


def test_looks_like_json_distinguishes_feeds() -> None:
    assert looks_like_json(b'  \n[{"a":1}]')
    assert not looks_like_json(b"<?xml version='1.0'?>")


def test_entry_becomes_article_with_utc_published() -> None:
    entries = wp_json_entries(_body(_POST))
    assert entries is not None
    feed = FeedDef(name="Jamestown", url="https://example.org/wp-json/wp/v2/posts")
    article = _entry_to_article(entries[0], feed)
    assert article is not None
    assert article.title == "China & Taiwan: a brief"
    assert article.published == datetime(2026, 12, 17, 9, 30, tzinfo=UTC)
