"""公開時刻の出どころ ``published_at_source`` (docs/article_time_contract.md T4)。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.pipeline.briefing import _resolve_published
from src.pipeline.grok_convert import grok_subarticle_source
from src.pipeline.persistence import _persist_article_outcomes, resolve_persisted_published_source
from src.storage.run_history import RunHistoryRepository, RunRecord
from src.tools.article_model import PUBLISHED_SOURCES, Article
from src.tools.content_extractor import ExtractionResult
from src.tools.direct_rss_source import FeedDef, _entry_to_article
from src.tools.discord_publisher import BriefingMessage
from src.ui.services.fill_rate_audit import METRICS

NOW = datetime(2026, 11, 28, 3, 0, tzinfo=UTC)
PAGE = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)


def _article(**kw: object) -> Article:
    base: dict[str, object] = {
        "id": "a1",
        "title": "t",
        "url": "https://example.com/a1",
        "summary_html": "",
        "published": NOW,
        "feed_title": "f",
        "feed_url": "https://example.com/",
    }
    base.update(kw)
    return Article(**base)  # type: ignore[arg-type]


def _feed() -> FeedDef:
    return FeedDef(name="f", url="https://example.com/feed")


def _entry(**kw: object) -> dict[str, object]:
    return {"link": "https://example.com/x", "title": "t", **kw}


def test_rss_published_parsed_is_feed() -> None:
    art = _entry_to_article(_entry(published_parsed=(2026, 11, 1, 0, 0, 0)), _feed())
    assert art is not None and art.published_source == "feed"


def test_rss_updated_only_is_feed_updated() -> None:
    art = _entry_to_article(_entry(updated_parsed=(2026, 11, 1, 0, 0, 0)), _feed())
    assert art is not None and art.published_source == "feed_updated"


def test_rss_without_date_is_ingest() -> None:
    art = _entry_to_article(_entry(), _feed())
    assert art is not None and art.published_source == "ingest"


def test_resolve_published_marks_page() -> None:
    art = _article(published_is_placeholder=True, published_source="placeholder")
    ext = ExtractionResult(
        url="https://example.com/a1",
        success=True,
        text="x" * 500,
        title="t",
        published_date=PAGE,
        extraction_method="trafilatura",
    )
    out = _resolve_published(art, ext)
    assert out.published_source == "page"


def test_persisted_source_page_when_replaced_from_msg() -> None:
    art = _article(published_is_placeholder=True, published_source="placeholder")
    msg = BriefingMessage(
        title="t", importance="medium", category="other", summary="s",
        metadata={"published": PAGE.isoformat()},
    )  # fmt: skip
    assert resolve_persisted_published_source(art, msg) == "page"


def test_persisted_source_placeholder_kept_when_not_resolved() -> None:
    art = _article(published_is_placeholder=True, published_source="placeholder")
    assert resolve_persisted_published_source(art, None) == "placeholder"


def test_persisted_source_none_when_route_did_not_set() -> None:
    assert resolve_persisted_published_source(_article(), None) is None


def test_grok_posted_at_is_post() -> None:
    parent = _article(published_source="ingest")
    sub = grok_subarticle_source(
        parent, "https://x.com/u/status/1", tweet_id="1", posted_at="2026-11-01T00:00:00Z"
    )
    assert sub.published_source == "post"


def test_grok_without_posted_at_keeps_parent_source() -> None:
    parent = _article(published_source="ingest")
    sub = grok_subarticle_source(parent, "https://x.com/u/status/1", tweet_id="1")
    assert sub.published_source == "ingest"


def test_persist_roundtrip(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "t.db")
    run_id = repo.start_run(RunRecord(started_at=NOW, pipeline="x", dry_run=False))
    art = _article(published_source="lastmod")
    _persist_article_outcomes(
        outcomes=[{"article_id": "a1", "msg": None, "status": "posted", "failure_reason": None}],
        articles_by_id={"a1": art},
        dedup_repo=repo,
        run_id=run_id,
    )
    rec = repo.get_article("a1")
    assert rec is not None and rec.published_at_source == "lastmod"


def test_all_sources_documented_values_are_known() -> None:
    assert {"page", "feed", "feed_updated", "lastmod", "post", "ingest", "placeholder"} == set(
        PUBLISHED_SOURCES
    )


def test_fill_rate_registers_published_at_source() -> None:
    assert "published_at_source" in {m.key for m in METRICS}
