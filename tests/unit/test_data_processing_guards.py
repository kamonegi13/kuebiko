"""2026-12-20 データ処理根本原因監査で導入したガード群の契約テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from src.eventnews.identifier_gate import missing_important_identifiers
from src.eventnews.models import EventNewsDraft, FactItem
from src.pipeline.persistence import (
    PUBLISHED_SOURCE_CLAMPED_FUTURE,
    _persist_article_entities,
    resolve_persisted_published,
    resolve_persisted_published_source,
)
from src.tools.article_model import Article
from src.tools.discord_publisher import BriefingMessage
from src.tools.identifier_catalog import build_catalog
from src.tools.identifier_match import extract_identifiers


class TestDotDateVersionExclusion:
    def test_european_dates_are_not_extracted_as_versions(self) -> None:
        text = "Reported on 01.12.2026 and updated 29.11.2026 for software 2.10.4 and 2026.12.1"
        versions = [i.raw for i in extract_identifiers(text) if i.kind == "version"]
        assert "01.12.2026" not in versions
        assert "29.11.2026" not in versions
        assert "2.10.4" in versions
        assert "2026.12.1" in versions

    def test_zero_padded_ymd_date_not_extracted_as_version(self) -> None:
        text = "Advisory dated 2026.12.01 affects firmware 4.2.1"
        versions = [i.raw for i in extract_identifiers(text) if i.kind == "version"]
        assert "2026.12.01" not in versions
        assert "4.2.1" in versions


class TestBulkVersionCoverageGate:
    def test_bulk_build_table_does_not_force_every_build_number(self) -> None:
        builds = [f"2.0.50727.{8990 + i}" for i in range(8)]
        catalog = build_catalog(["Affected builds: " + ", ".join(builds) + " (CVE-2026-12345)"])
        draft = EventNewsDraft(
            headline="test",
            bluf="CVE-2026-12345 affects .NET build 2.0.50727.8990 and others.",
            facts=[FactItem(text="Patched in 2.0.50727.8990.", source_index=1)],
        )
        missing = missing_important_identifiers(draft, catalog)
        assert all(kind != "version" for _, _, kind in missing)

    def test_small_version_list_still_flags_missing_version(self) -> None:
        catalog = build_catalog(["Fixed in 1.8.6 and 1.9.2 (CVE-2026-12345)."])
        draft = EventNewsDraft(
            headline="test",
            bluf="CVE-2026-12345 fixed in 1.8.6.",
            facts=[],
        )
        missing = missing_important_identifiers(draft, catalog)
        assert any(raw == "1.9.2" and kind == "version" for _, raw, kind in missing)


class TestFuturePublishedClamp:
    def test_future_published_at_is_clamped_to_now(self) -> None:
        now = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
        future = now + timedelta(days=11)
        art = Article(
            id="rss:https://example.invalid/1",
            title="Test",
            url="https://example.invalid/1",
            published=future,
            summary_html="",
            feed_title="TestFeed",
            feed_url="https://example.invalid/feed",
            published_source="feed",
        )
        assert resolve_persisted_published(art, None, now=now) == now
        assert (
            resolve_persisted_published_source(art, None, now=now)
            == PUBLISHED_SOURCE_CLAMPED_FUTURE
        )

    def test_normal_published_at_is_preserved(self) -> None:
        now = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
        normal = now - timedelta(hours=3)
        art = Article(
            id="rss:https://example.invalid/2",
            title="Test",
            url="https://example.invalid/2",
            published=normal,
            summary_html="",
            feed_title="TestFeed",
            feed_url="https://example.invalid/feed",
            published_source="feed",
        )
        assert resolve_persisted_published(art, None, now=now) == normal
        assert resolve_persisted_published_source(art, None, now=now) == "feed"


class TestArticleTypeVictimOrgContract:
    @pytest.mark.parametrize("article_type", ["recap", "opinion", "advisory"])
    def test_non_single_incident_article_types_skip_victim_org(self, article_type: str) -> None:
        recorded: list[tuple[str, str]] = []

        class _FakeRepo:
            def add_article_entities(
                self, article_id: str, entities: list[tuple[str, str]]
            ) -> None:
                recorded.extend(entities)

        msg = BriefingMessage(
            title="Weekly roundup",
            summary="Summary",
            url="https://example.invalid/r",
            category="breach",
            importance="medium",
            metadata={"article_type": article_type, "victim_orgs": ["Acme Corp"]},
        )
        _persist_article_entities(
            dedup_repo=_FakeRepo(),  # type: ignore[arg-type]
            article_id="art-1",
            msg=msg,
        )
        assert not any(et == "victim_org" for et, _ in recorded)

    def test_breaking_article_persists_victim_org(self) -> None:
        recorded: list[tuple[str, str]] = []

        class _FakeRepo:
            def add_article_entities(
                self, article_id: str, entities: list[tuple[str, str]]
            ) -> None:
                recorded.extend(entities)

        msg = BriefingMessage(
            title="Acme Corp breached",
            summary="Summary",
            url="https://example.invalid/b",
            category="breach",
            importance="high",
            metadata={"article_type": "breaking", "victim_orgs": ["Acme Corp"]},
        )
        _persist_article_entities(
            dedup_repo=_FakeRepo(),  # type: ignore[arg-type]
            article_id="art-2",
            msg=msg,
        )
        assert ("victim_org", "Acme Corp") in recorded


class TestPairJudgeMaxTokens:
    @pytest.mark.asyncio
    async def test_judge_pair_passes_bounded_max_tokens(self) -> None:
        from src.eventnews.pair_judge import _PAIR_JUDGE_MAX_TOKENS, judge_pair

        captured: dict[str, Any] = {}

        class _FakeLLM:
            async def generate_structured(self, prompt: str, schema: Any, **kwargs: Any) -> Any:
                captured.update(kwargs)
                return SimpleNamespace(same_event=True)

        res = await judge_pair(_FakeLLM(), "prompt")  # type: ignore[arg-type]
        assert res is True
        assert captured["max_tokens"] == _PAIR_JUDGE_MAX_TOKENS
        assert _PAIR_JUDGE_MAX_TOKENS <= 512


class TestFeedSummarySourceBreakdownGate:
    def _member(self, aid: str, feed: str, body_source: str) -> Any:
        from src.eventnews.models import MemberArticle

        return MemberArticle(
            article_id=aid,
            title="t",
            url=f"https://{feed}.example/1",
            feed_title=feed,
            feed_url=f"https://{feed}.example/rss",
            host=f"{feed}.example",
            importance="high",
            category="breach",
            status="posted",
            anchor_ts=datetime(2026, 12, 20, tzinfo=UTC),
            summary="s",
            body="b",
            entities=frozenset(),
            body_source=body_source,
        )

    def test_feed_summary_does_not_inflate_multi_source_independent_count(self) -> None:
        from src.eventnews.state import compute_source_breakdown

        members = [
            self._member("a1", "bleeping", "article"),
            self._member("a2", "gbhackers", "feed_summary"),
        ]
        bd = compute_source_breakdown(members)
        assert bd.independent == 1

    def test_solo_feed_summary_still_counts_as_one(self) -> None:
        from src.eventnews.state import compute_source_breakdown

        members = [self._member("a1", "scmp", "feed_summary")]
        bd = compute_source_breakdown(members)
        assert bd.independent == 1
