"""Unit tests for src.tools.direct_rss_source."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from src.tools.article_model import Article
from src.tools.direct_rss_source import (
    DirectRssSource,
    FeedDef,
    FetchResult,
    SeenHashFilter,
    _entry_to_article,
    load_feeds_config,
)
from src.tools.user_agent import NEUTRAL_BOT_UA


class TestFeedsConfigLoading:
    def test_loads_yaml_file(self, tmp_path: Path) -> None:
        yaml_text = """
feeds:
  - name: "Test Feed 1"
    url: "https://example.com/feed1.xml"
    enabled: true
  - name: "Test Feed 2"
    url: "https://example.com/feed2.xml"
    enabled: false
    folder: "research"
"""
        p = tmp_path / "sources/feeds.yaml"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml_text)
        cfg = load_feeds_config(p)
        assert len(cfg.feeds) == 2
        assert cfg.feeds[0].name == "Test Feed 1"
        assert cfg.feeds[0].enabled is True
        assert cfg.feeds[1].enabled is False
        assert cfg.feeds[1].folder == "research"

    def test_returns_empty_when_file_missing(self, tmp_path: Path) -> None:
        cfg = load_feeds_config(tmp_path / "missing.yaml")
        assert cfg.feeds == []

    def test_returns_empty_when_yaml_has_no_feeds(self, tmp_path: Path) -> None:
        p = tmp_path / "sources/feeds.yaml"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("feeds: []")
        cfg = load_feeds_config(p)
        assert cfg.feeds == []


class TestEntryToArticle:
    def test_basic_entry_with_all_fields(self) -> None:
        from time import struct_time

        entry = {
            "id": "https://example.com/post-1",
            "link": "https://example.com/post-1",
            "title": "Test Article Title",
            "summary": "Test summary HTML",
            "author": "John Doe",
            "published_parsed": struct_time((2026, 5, 25, 10, 30, 0, 0, 145, 0)),
        }
        feed = FeedDef(name="Test Feed", url="https://example.com/feed.xml")
        article = _entry_to_article(entry, feed)
        assert article is not None
        assert article.id == "rss:https://example.com/post-1"
        assert article.title == "Test Article Title"
        assert article.url == "https://example.com/post-1"
        assert article.author == "John Doe"
        assert article.feed_title == "Test Feed"
        assert article.published.year == 2026

    def test_skips_entry_without_link(self) -> None:
        entry = {
            "title": "No Link",
            "summary": "x",
        }
        feed = FeedDef(name="Test", url="https://example.com/feed.xml")
        assert _entry_to_article(entry, feed) is None

    def test_uses_url_hash_when_id_missing(self) -> None:
        entry = {
            "link": "https://example.com/post-2",
            "title": "Title",
        }
        feed = FeedDef(name="Test", url="https://example.com/feed.xml")
        article = _entry_to_article(entry, feed)
        assert article is not None
        assert article.id.startswith("rss:")
        # hash is 16 chars
        assert len(article.id) == len("rss:") + 16

    def test_falls_back_to_updated_when_published_missing(self) -> None:
        from time import struct_time

        entry = {
            "link": "https://example.com/post-3",
            "title": "T",
            "updated_parsed": struct_time((2026, 1, 1, 0, 0, 0, 0, 1, 0)),
        }
        feed = FeedDef(name="T", url="https://x.com/feed.xml")
        article = _entry_to_article(entry, feed)
        assert article is not None
        assert article.published.year == 2026
        assert article.published.month == 1

    def test_handles_empty_title(self) -> None:
        entry = {"link": "https://x.com/a", "title": ""}
        feed = FeedDef(name="T", url="https://x.com/feed.xml")
        article = _entry_to_article(entry, feed)
        assert article is not None
        assert article.title == "(no title)"

    def test_extracts_content_when_summary_missing(self) -> None:
        entry = {
            "link": "https://x.com/a",
            "title": "T",
            "content": [{"value": "<p>content body</p>", "type": "text/html"}],
        }
        feed = FeedDef(name="T", url="https://x.com/feed.xml")
        article = _entry_to_article(entry, feed)
        assert article is not None
        assert "content body" in article.summary_html


class TestDirectRssSourceFetch:
    @pytest.mark.asyncio
    async def test_returns_empty_when_no_feeds(self) -> None:
        source = DirectRssSource(feeds=[])
        result = await source.fetch(max_count=10)
        assert result == []

    @pytest.mark.asyncio
    async def test_filters_disabled_feeds(self) -> None:
        feeds = [
            FeedDef(name="A", url="https://a.example/feed.xml", enabled=True),
            FeedDef(name="B", url="https://b.example/feed.xml", enabled=False),
        ]
        source = DirectRssSource(feeds=feeds)
        assert len(source._feeds) == 1  # noqa: SLF001
        assert source._feeds[0].name == "A"  # noqa: SLF001

    @pytest.mark.asyncio
    async def test_fetch_handles_http_error_gracefully(self) -> None:
        from src.tools.direct_rss_source import FetchResult

        feeds = [FeedDef(name="A", url="https://a.example/feed.xml")]
        source = DirectRssSource(feeds=feeds)

        mock_result = FetchResult(feed=feeds[0], articles=[], error="http: timeout")
        with patch(
            "src.tools.direct_rss_source._fetch_one_feed",
            new=AsyncMock(return_value=mock_result),
        ):
            result = await source.fetch(max_count=10)
        # 失敗 feed は drop、空 list が返る
        assert result == []

    @pytest.mark.asyncio
    async def test_fetch_sorts_articles_by_published_desc(self) -> None:
        from src.tools.article_model import Article
        from src.tools.direct_rss_source import FetchResult

        old_article = Article(
            id="rss:old",
            title="Old",
            url="https://a.example/old",
            summary_html="",
            published=datetime(2026, 5, 1, tzinfo=UTC),
            feed_title="A",
            feed_url="https://a.example/feed.xml",
        )
        new_article = Article(
            id="rss:new",
            title="New",
            url="https://a.example/new",
            summary_html="",
            published=datetime(2026, 5, 25, tzinfo=UTC),
            feed_title="A",
            feed_url="https://a.example/feed.xml",
        )

        feeds = [FeedDef(name="A", url="https://a.example/feed.xml")]
        source = DirectRssSource(feeds=feeds)
        mock_result = FetchResult(feed=feeds[0], articles=[old_article, new_article])

        with patch(
            "src.tools.direct_rss_source._fetch_one_feed",
            new=AsyncMock(return_value=mock_result),
        ):
            result = await source.fetch(max_count=10)

        assert len(result) == 2
        assert result[0].id == "rss:new"
        assert result[1].id == "rss:old"

    @pytest.mark.asyncio
    async def test_fetch_respects_max_count(self) -> None:
        from src.tools.article_model import Article
        from src.tools.direct_rss_source import FetchResult

        articles = [
            Article(
                id=f"rss:{i}",
                title=f"Title {i}",
                url=f"https://a.example/{i}",
                summary_html="",
                published=datetime(2026, 5, 25 - i, tzinfo=UTC),
                feed_title="A",
                feed_url="https://a.example/feed.xml",
            )
            for i in range(10)
        ]
        feeds = [FeedDef(name="A", url="https://a.example/feed.xml")]
        source = DirectRssSource(feeds=feeds)
        mock_result = FetchResult(feed=feeds[0], articles=articles)

        with patch(
            "src.tools.direct_rss_source._fetch_one_feed",
            new=AsyncMock(return_value=mock_result),
        ):
            result = await source.fetch(max_count=3)
        assert len(result) == 3


def _art(feed: str, slug: str, days_ago: float) -> Article:
    """published が days_ago 日前の Article を作る (P0 テスト用 helper)。"""
    from datetime import timedelta

    return Article(
        id=f"rss:{feed}:{slug}",
        title=f"{feed} {slug}",
        url=f"https://{feed}.example/{slug}",
        summary_html="",
        published=datetime.now(UTC) - timedelta(days=days_ago),
        feed_title=feed,
        feed_url=f"https://{feed}.example/feed.xml",
    )


def _patch_feeds(
    results_by_feed: dict[str, list[Article]],
) -> AbstractContextManager[Any]:
    """_fetch_one_feed を feed 名で振り分ける patch を返す。"""

    async def _fake(
        client: httpx.AsyncClient,
        feed: FeedDef,
        per_feed_limit: int = 50,
        user_agent: str = "",
    ) -> FetchResult:
        return FetchResult(feed=feed, articles=results_by_feed.get(feed.name, []))

    return patch("src.tools.direct_rss_source._fetch_one_feed", new=_fake)


class TestUnseenFirstSelection:
    """P0 収集飢餓の根治: seen 除外を切り詰めの前に行う。

    旧実装は全 feed 混合 pool を published 降順 top-N に切ってから dedup していたため、
    低頻度/バッチ日付 feed の未見記事が高頻度 feed に永遠に押し出されていた
    (CISA KEV advisories 6 週間無音の実測病理)。
    """

    def _seen_filter_for(self, seen_urls: set[str]) -> SeenHashFilter:
        from src.tools.url_normalizer import url_hash

        seen_hashes = {url_hash(u) for u in seen_urls}

        def _filter(hashes: Sequence[str]) -> set[str]:
            return {h for h in hashes if h in seen_hashes}

        return _filter

    @pytest.mark.asyncio
    async def test_unseen_older_items_survive_seen_newer_flood(self) -> None:
        # feed A: 新しいが全て seen 済み 150 件 / feed B: 数日前だが未見 3 件
        noisy = [_art("noisy", f"n{i}", days_ago=0.01 * i) for i in range(150)]
        quiet = [_art("quiet", f"q{i}", days_ago=3 + i) for i in range(3)]
        feeds = [
            FeedDef(name="noisy", url="https://noisy.example/feed.xml"),
            FeedDef(name="quiet", url="https://quiet.example/feed.xml"),
        ]
        source = DirectRssSource(
            feeds=feeds,
            seen_hash_filter=self._seen_filter_for({a.url for a in noisy}),
        )
        with _patch_feeds({"noisy": noisy, "quiet": quiet}):
            result = await source.fetch(max_count=100)
        assert {a.feed_title for a in result} == {"quiet"}
        assert len(result) == 3

    @pytest.mark.asyncio
    async def test_fairness_across_feeds_when_unseen_exceeds_cap(self) -> None:
        # A に未見 20 (新しい)、B に未見 3 (古い)、max=10 → B の 3 件が必ず含まれる
        a = [_art("a", f"a{i}", days_ago=0.01 * i) for i in range(20)]
        b = [_art("b", f"b{i}", days_ago=5 + i) for i in range(3)]
        feeds = [
            FeedDef(name="a", url="https://a.example/feed.xml"),
            FeedDef(name="b", url="https://b.example/feed.xml"),
        ]
        source = DirectRssSource(feeds=feeds, seen_hash_filter=lambda h: set())
        with _patch_feeds({"a": a, "b": b}):
            result = await source.fetch(max_count=10)
        assert len(result) == 10
        assert sum(1 for x in result if x.feed_title == "b") == 3

    @pytest.mark.asyncio
    async def test_age_guard_excludes_stale_unseen(self) -> None:
        # 未見でも published が上限日数より古い item は返さない (新規 feed の過去記事流入防止)
        fresh = _art("f", "fresh", days_ago=2)
        stale = _art("f", "stale", days_ago=30)
        feeds = [FeedDef(name="f", url="https://f.example/feed.xml")]
        source = DirectRssSource(feeds=feeds, seen_hash_filter=lambda h: set())
        with _patch_feeds({"f": [fresh, stale]}):
            result = await source.fetch(max_count=10)
        assert [a.id for a in result] == [fresh.id]

    @pytest.mark.asyncio
    async def test_intra_batch_url_duplicate_removed(self) -> None:
        # 同一 URL が複数 feed から来たら 1 件に
        x1 = _art("f1", "same", days_ago=1)
        x2 = _art("f2", "other", days_ago=1).model_copy(update={"url": x1.url})
        feeds = [
            FeedDef(name="f1", url="https://f1.example/feed.xml"),
            FeedDef(name="f2", url="https://f2.example/feed.xml"),
        ]
        source = DirectRssSource(feeds=feeds, seen_hash_filter=lambda h: set())
        with _patch_feeds({"f1": [x1], "f2": [x2]}):
            result = await source.fetch(max_count=10)
        assert len(result) == 1

    @pytest.mark.asyncio
    async def test_no_filter_keeps_legacy_topn_behavior(self) -> None:
        # seen_hash_filter 未指定なら従来どおり published 降順 top-N (独立利用/旧テスト互換)
        arts = [_art("a", f"x{i}", days_ago=i) for i in range(5)]
        feeds = [FeedDef(name="a", url="https://a.example/feed.xml")]
        source = DirectRssSource(feeds=feeds)
        with _patch_feeds({"a": arts}):
            result = await source.fetch(max_count=2)
        assert [a.id for a in result] == [arts[0].id, arts[1].id]


class TestFetchOneFeedEscalation:
    """本番 feed 取得の段階エスカレーション (2026-08-01 Security Joes 型の回帰防止)。

    プレビュー経路にしか無かった browser UA fallback を fetch_policy に集約し、
    本番の毎時 fetch も同じポリシーを通ることを固定する。
    """

    RSS_BODY = (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>'
        "<item><title>a1</title><link>https://x.test/a1</link>"
        "<pubDate>Thu, 30 Jul 2026 14:00:00 +0000</pubDate></item>"
        "</channel></rss>"
    )

    def _transport(self, bot_status: int, ua_log: list[str]) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            ua = request.headers.get("User-Agent", "")
            ua_log.append(ua)
            if ua == NEUTRAL_BOT_UA:
                if bot_status != 200:
                    return httpx.Response(bot_status, text="blocked")
                return httpx.Response(200, text=self.RSS_BODY)
            return httpx.Response(200, text=self.RSS_BODY)

        return httpx.MockTransport(handler)

    @pytest.mark.asyncio
    async def test_bot_blocked_feed_recovers_via_browser_ua(self) -> None:
        from src.tools.direct_rss_source import _fetch_one_feed

        ua_log: list[str] = []
        feed = FeedDef(name="Blocked Feed", url="https://x.test/feed.xml")
        async with httpx.AsyncClient(transport=self._transport(403, ua_log)) as client:
            result = await _fetch_one_feed(client, feed, user_agent=NEUTRAL_BOT_UA)
        assert result.error is None
        assert len(result.articles) == 1
        assert result.stage == "browser"
        assert len(ua_log) == 2 and ua_log[1] != NEUTRAL_BOT_UA

    @pytest.mark.asyncio
    async def test_healthy_feed_stays_on_bot_ua(self) -> None:
        from src.tools.direct_rss_source import _fetch_one_feed

        ua_log: list[str] = []
        feed = FeedDef(name="Healthy Feed", url="https://x.test/feed.xml")
        async with httpx.AsyncClient(transport=self._transport(200, ua_log)) as client:
            result = await _fetch_one_feed(client, feed, user_agent=NEUTRAL_BOT_UA)
        assert result.error is None
        assert result.stage == "bot"
        assert ua_log == [NEUTRAL_BOT_UA]  # 礼儀正しい既定のまま 1 回のみ

    @pytest.mark.asyncio
    async def test_non_block_error_is_reported_without_escalation(self) -> None:
        from src.tools.direct_rss_source import _fetch_one_feed

        ua_log: list[str] = []
        feed = FeedDef(name="Gone Feed", url="https://x.test/feed.xml")
        async with httpx.AsyncClient(transport=self._transport(404, ua_log)) as client:
            result = await _fetch_one_feed(client, feed, user_agent=NEUTRAL_BOT_UA)
        assert result.error is not None and "404" in result.error
        assert len(ua_log) == 1  # 404 は UA の問題ではないのでエスカレーションしない


class TestFairFeedOrder:
    """公平枠の feed 巡回順 (RSS_FAIR_ORDER)。未見 feed 数 > max_count でも末尾が飢餓しない。"""

    _FEED_COUNT = 12
    _MAX_COUNT = 5
    _ITEMS_PER_FEED = 3

    def _source(self) -> DirectRssSource:
        return DirectRssSource(feeds=[], seen_hash_filter=lambda h: set())

    def _pool(self) -> list[Article]:
        return [
            _art(f"feed{i:02d}", f"s{j}", days_ago=1 + j + i * 0.01)
            for i in range(self._FEED_COUNT)
            for j in range(self._ITEMS_PER_FEED)
        ]

    def _hour(self, k: int) -> datetime:
        return datetime(2026, 10, 31, tzinfo=UTC) + timedelta(hours=k)

    def test_no_feed_starves_across_simulated_runs(self) -> None:
        source = self._source()
        selected_feeds: set[str] = set()
        runs = -(-self._FEED_COUNT // self._MAX_COUNT)  # ceil
        for k in range(runs):
            picked, _ = source._select_unseen_fair(
                self._pool(), self._MAX_COUNT, now=self._hour(k), order_mode="rotate"
            )
            selected_feeds |= {a.feed_title for a in picked}
        assert len(selected_feeds) == self._FEED_COUNT

    def test_name_mode_reproduces_starvation(self) -> None:
        source = self._source()
        picked_feeds: set[str] = set()
        for k in range(10):
            picked, _ = source._select_unseen_fair(
                self._pool(), self._MAX_COUNT, now=self._hour(k), order_mode="name"
            )
            picked_feeds |= {a.feed_title for a in picked}
        assert len(picked_feeds) == self._MAX_COUNT

    @pytest.mark.parametrize("mode", ["rotate", "oldest", "name"])
    def test_selection_is_deterministic(self, mode: str) -> None:
        source = self._source()
        now = self._hour(7)
        first, _ = source._select_unseen_fair(
            self._pool(), self._MAX_COUNT, now=now, order_mode=mode
        )
        second, _ = source._select_unseen_fair(
            list(reversed(self._pool())), self._MAX_COUNT, now=now, order_mode=mode
        )
        assert [a.id for a in first] == [a.id for a in second]

    @pytest.mark.parametrize("mode", ["rotate", "oldest", "name"])
    def test_max_count_respected_and_newest_first_within_feed(self, mode: str) -> None:
        source = self._source()
        # 1 feed に未見が多数あっても、1 周目は各 feed 最新 1 件 (feed 内は新しい順)
        picked, _ = source._select_unseen_fair(
            self._pool(), self._MAX_COUNT, now=self._hour(3), order_mode=mode
        )
        assert len(picked) == self._MAX_COUNT
        assert all(a.id.endswith(":s0") for a in picked)  # 各 feed の最新 (s0) だけ

    def test_wide_cap_takes_per_feed_newest_before_older(self) -> None:
        source = self._source()
        cap = self._FEED_COUNT + 2
        picked, _ = source._select_unseen_fair(
            self._pool(), cap, now=self._hour(0), order_mode="rotate"
        )
        by_feed: dict[str, list[str]] = {}
        for a in picked:
            by_feed.setdefault(a.feed_title, []).append(a.id.rsplit(":", 1)[1])
        assert all("s0" in v for v in by_feed.values())
        assert sum(len(v) for v in by_feed.values()) == cap

    def test_oldest_mode_puts_feed_with_oldest_unseen_first(self) -> None:
        source = self._source()
        pool = [_art("zzz", "old", days_ago=12)] + [
            _art(f"a{i}", "x", days_ago=1) for i in range(6)
        ]
        picked, _ = source._select_unseen_fair(pool, 3, now=self._hour(0), order_mode="oldest")
        assert "zzz" in {a.feed_title for a in picked}


def test_rotate_reaches_every_feed_when_gcd_is_large() -> None:
    """n=60・max=45 (gcd 15) でも毎時 ceil(n/max) 回の窓で全 feed に届く (10-31 レビュー)。"""
    n, m = 60, 45
    reached: set[int] = set()
    for hour in range(2):
        start = (hour * m) % n
        reached.update((start + i) % n for i in range(m))
    assert reached == set(range(n))


class TestFeedPublishedTimezone:
    """時間帯の無い pubDate を feed ごとの時間帯で読む (2026-11-20、11-19 監査 D2 P1-8b)。

    iThome は ``2026-11-19 18:24`` (台湾時間・時間帯なし) を出し、feedparser が UTC と
    みなして取り込み時刻より約 8 時間未来になっていた (901 件中 739 件)。
    """

    def _entry(self, raw: str, parsed: tuple[int, ...]) -> dict[str, object]:
        from time import struct_time

        return {
            "link": "https://example.com/a",
            "title": "t",
            "published": raw,
            "published_parsed": struct_time((*parsed, 0, 0, 0)),
        }

    def test_naive_date_is_read_in_feed_timezone(self) -> None:
        from datetime import UTC, datetime

        feed = FeedDef(name="tw", url="https://x/rss", published_tz="Asia/Taipei")
        article = _entry_to_article(
            self._entry("2026-11-19 18:24", (2026, 11, 19, 18, 24, 0)), feed
        )
        assert article is not None
        assert article.published == datetime(2026, 11, 19, 10, 24, tzinfo=UTC)

    def test_date_with_offset_is_unchanged(self) -> None:
        from datetime import UTC, datetime

        feed = FeedDef(name="tw", url="https://x/rss", published_tz="Asia/Taipei")
        raw = "Thu, 19 Nov 2026 10:24:00 +0000"
        article = _entry_to_article(self._entry(raw, (2026, 11, 19, 10, 24, 0)), feed)
        assert article is not None
        assert article.published == datetime(2026, 11, 19, 10, 24, tzinfo=UTC)

    def test_no_timezone_setting_keeps_old_behavior(self) -> None:
        from datetime import UTC, datetime

        feed = FeedDef(name="x", url="https://x/rss")
        article = _entry_to_article(
            self._entry("2026-11-19 18:24", (2026, 11, 19, 18, 24, 0)), feed
        )
        assert article is not None
        assert article.published == datetime(2026, 11, 19, 18, 24, tzinfo=UTC)

    def test_invalid_timezone_is_rejected(self) -> None:
        import pydantic
        import pytest

        with pytest.raises(pydantic.ValidationError):
            FeedDef(name="x", url="https://x/rss", published_tz="Not/AZone")


class TestUrlExcludePattern:
    """RSS フィードの url_exclude_pattern 検証と除外動作 (2026-12-19)。"""

    def test_invalid_regex_is_rejected(self) -> None:
        import pydantic

        with pytest.raises(pydantic.ValidationError):
            FeedDef(name="fdd", url="https://www.fdd.org/feed/", url_exclude_pattern="[unclosed")

    def test_blank_pattern_normalizes_to_none(self) -> None:
        feed = FeedDef(name="fdd", url="https://www.fdd.org/feed/", url_exclude_pattern="   ")
        assert feed.url_exclude_pattern is None

    @pytest.mark.asyncio
    async def test_fetch_one_feed_skips_excluded_urls(self) -> None:
        from src.tools.direct_rss_source import _fetch_one_feed

        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>FDD</title>
  <item><title>Skip</title><link>https://www.fdd.org/in_the_news/foo/</link></item>
  <item><title>Keep</title><link>https://www.fdd.org/analysis/2026/12/bar/</link></item>
</channel></rss>"""
        feed = FeedDef(
            name="FDD",
            url="https://www.fdd.org/feed/",
            url_exclude_pattern="/in_the_news/",
        )
        fake_resp = httpx.Response(200, content=xml, request=httpx.Request("GET", feed.url))
        with patch(
            "src.tools.direct_rss_source.staged_get",
            AsyncMock(return_value=(fake_resp, "bot")),
        ):
            res = await _fetch_one_feed(
                httpx.AsyncClient(), feed, per_feed_limit=10, user_agent="ua"
            )
        assert [a.url for a in res.articles] == ["https://www.fdd.org/analysis/2026/12/bar/"]


class TestKeepFragment:
    """JB-06: keep_fragment feed preserves fragment identity and feed body."""

    def test_keep_fragment_items_hash_distinct(self) -> None:
        from src.tools.url_normalizer import url_hash

        feed = FeedDef(
            name="GCP Security Bulletins",
            url="https://cloud.google.com/feeds/google-cloud-security-bulletins.xml",
            keep_fragment=True,
        )
        a1 = _entry_to_article(
            {
                "link": "https://cloud.google.com/support/bulletins#gcp-2026-001",
                "title": "GCP-2026-001",
                "summary": "<p>First bulletin</p>",
            },
            feed,
        )
        a2 = _entry_to_article(
            {
                "link": "https://cloud.google.com/support/bulletins#gcp-2026-002",
                "title": "GCP-2026-002",
                "summary": "<p>Second bulletin</p>",
            },
            feed,
        )
        assert a1 is not None and a2 is not None
        assert "kb_item=gcp-2026-001" in a1.url and a1.url.endswith("#gcp-2026-001")
        assert "kb_item=gcp-2026-002" in a2.url and a2.url.endswith("#gcp-2026-002")
        assert url_hash(a1.url) != url_hash(a2.url)

    def test_default_feed_still_collapses_fragment(self) -> None:
        from src.tools.url_normalizer import url_hash

        feed = FeedDef(name="Normal", url="https://example.com/rss")
        a1 = _entry_to_article(
            {"link": "https://example.com/page#one", "title": "One", "summary": "<p>A</p>"},
            feed,
        )
        a2 = _entry_to_article(
            {"link": "https://example.com/page#two", "title": "Two", "summary": "<p>B</p>"},
            feed,
        )
        assert a1 is not None and a2 is not None
        assert "kb_item=" not in a1.url
        assert a1.body_text is None
        assert url_hash(a1.url) == url_hash(a2.url)

    def test_fragment_item_uses_feed_body(self) -> None:
        feed = FeedDef(
            name="GCP Security Bulletins",
            url="https://cloud.google.com/feeds/google-cloud-security-bulletins.xml",
            keep_fragment=True,
        )
        a = _entry_to_article(
            {
                "link": "https://cloud.google.com/support/bulletins?hl=en#gcp-2026-003",
                "title": "GCP-2026-003",
                "summary": "<p>CVE-2026-9999 affects <b>Cloud Run</b>.</p>",
            },
            feed,
        )
        assert a is not None
        assert "?hl=en&kb_item=gcp-2026-003#gcp-2026-003" in a.url
        assert a.body_text is not None
        assert "CVE-2026-9999" in a.body_text and "Cloud Run" in a.body_text
        assert "<p>" not in a.body_text and "<b>" not in a.body_text

    def test_fragment_item_with_empty_summary_uses_title(self) -> None:
        feed = FeedDef(
            name="GCP Security Bulletins",
            url="https://cloud.google.com/feeds/google-cloud-security-bulletins.xml",
            keep_fragment=True,
        )
        a = _entry_to_article(
            {
                "link": "https://cloud.google.com/support/bulletins#gcp-2026-004",
                "title": "GCP-2026-004 Title",
                "summary": "   ",
            },
            feed,
        )
        assert a is not None
        assert a.body_text == "GCP-2026-004 Title"

    def test_source_manager_preserves_keep_fragment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from src.sources import source_store
        from src.ui.api import _source_manager

        saved: list[dict[str, Any]] = []
        entries = [
            {
                "name": "GCP Security Bulletins",
                "url": "https://cloud.google.com/feeds/google-cloud-security-bulletins.xml",
                "enabled": True,
                "folder": "advisory",
                "keep_fragment": True,
            }
        ]
        monkeypatch.setattr(source_store, "load_entries", lambda _t: [dict(e) for e in entries])
        monkeypatch.setattr(source_store, "save_entries", lambda _t, es, **_kw: saved.extend(es))
        affected, _ = _source_manager.set_folder(
            ["https://cloud.google.com/feeds/google-cloud-security-bulletins.xml"], "cloud"
        )
        assert affected == 1
        assert saved[0]["folder"] == "cloud"
        assert saved[0]["keep_fragment"] is True


class TestDuplicateAndCategoryLinks:
    """JB-07: duplicate / category / tag links fall back to same-host guid URL."""

    @pytest.mark.asyncio
    async def test_duplicate_entry_links_fall_back_to_guid(self) -> None:
        from src.tools.direct_rss_source import _fetch_one_feed

        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Qualys</title>
  <item>
    <title>Post 1</title>
    <link>https://blog.qualys.com/news</link>
    <guid>https://blog.qualys.com/?p=101</guid>
  </item>
  <item>
    <title>Post 2</title>
    <link>https://blog.qualys.com/news</link>
    <guid>https://blog.qualys.com/?p=102</guid>
  </item>
</channel></rss>"""
        feed = FeedDef(name="Qualys Security Blog", url="https://blog.qualys.com/feed")
        fake_resp = httpx.Response(200, content=xml, request=httpx.Request("GET", feed.url))
        with patch(
            "src.tools.direct_rss_source.staged_get",
            AsyncMock(return_value=(fake_resp, "bot")),
        ):
            res = await _fetch_one_feed(
                httpx.AsyncClient(), feed, per_feed_limit=10, user_agent="ua"
            )
        assert [a.url for a in res.articles] == [
            "https://blog.qualys.com/?p=101",
            "https://blog.qualys.com/?p=102",
        ]

    @pytest.mark.asyncio
    async def test_category_link_falls_back_to_guid(self) -> None:
        from src.tools.direct_rss_source import _fetch_one_feed

        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Qualys</title>
  <item>
    <title>Single Category Link</title>
    <link>https://blog.qualys.com/category/vulnerabilities-threat-research</link>
    <guid>https://blog.qualys.com/?p=201</guid>
  </item>
</channel></rss>"""
        feed = FeedDef(name="Qualys Security Blog", url="https://blog.qualys.com/feed")
        fake_resp = httpx.Response(200, content=xml, request=httpx.Request("GET", feed.url))
        with patch(
            "src.tools.direct_rss_source.staged_get",
            AsyncMock(return_value=(fake_resp, "bot")),
        ):
            res = await _fetch_one_feed(
                httpx.AsyncClient(), feed, per_feed_limit=10, user_agent="ua"
            )
        assert [a.url for a in res.articles] == ["https://blog.qualys.com/?p=201"]

    def test_non_url_guid_is_not_used(self) -> None:
        from src.tools.direct_rss_source import _pick_link

        link = "https://blog.qualys.com/category/research"
        assert _pick_link({"link": link, "id": "urn:uuid:12345"}, {link: 2}) == link
        assert _pick_link({"link": link, "id": "https://other.example/?p=1"}, {link: 2}) == link


@pytest.mark.asyncio
async def test_outcome_records_newest_and_distinct() -> None:
    """JB-08: SourceFetchOutcome が newest_item_at / offered / distinct / http status を持つ。"""
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Test</title>
      <item>
        <title>Older</title>
        <link>https://example.com/same</link>
        <pubDate>Mon, 01 Dec 2026 00:00:00 GMT</pubDate>
      </item>
      <item>
        <title>Newer duplicate link</title>
        <link>https://example.com/same</link>
        <pubDate>Tue, 15 Dec 2026 12:30:00 GMT</pubDate>
      </item>
      <item>
        <title>Second unique</title>
        <link>https://example.com/other</link>
        <pubDate>Sun, 10 Dec 2026 00:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""
    feed = FeedDef(name="Dup Feed", url="https://example.com/feed.xml")
    src = DirectRssSource([feed])
    resp = httpx.Response(200, content=xml, request=httpx.Request("GET", feed.url))
    with patch("src.tools.direct_rss_source.staged_get", new=AsyncMock(return_value=(resp, "bot"))):
        await src.fetch(max_count=10)
    outcomes = src.last_fetch_health()
    assert len(outcomes) == 1
    o = outcomes[0]
    assert o.ok is True
    assert o.items_offered == 3
    assert o.items_distinct == 2
    assert o.newest_item_at is not None and o.newest_item_at.startswith("2026-12-15T12:30:00")
    assert o.last_http_status == 200
    assert len(o.as_row()) == 9
