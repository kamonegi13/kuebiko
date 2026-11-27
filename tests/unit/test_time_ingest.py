"""記事の公開時刻の取り込み (docs/article_time_contract.md §2、T1〜T3)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.grok.jsonl_parser import TweetRecord
from src.pipeline.grok_convert import grok_subarticle_source
from src.pipeline.persistence import _persist_article_outcomes, resolve_persisted_published
from src.sources.ransomware_ingest import _parse_dt, _to_dt
from src.storage.run_history import RunHistoryRepository, RunRecord
from src.tools import direct_rss_source
from src.tools.article_model import Article
from src.tools.direct_rss_source import FeedDef, log_future_published
from src.tools.discord_publisher import BriefingMessage

INGESTED = datetime(2026, 11, 16, 3, 0, tzinfo=UTC)
PAGE_DATE = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)


def _article(**kw: object) -> Article:
    base: dict[str, object] = {
        "id": "a1",
        "title": "t",
        "url": "https://example.com/a1",
        "summary_html": "",
        "published": INGESTED,
        "feed_title": "f",
        "feed_url": "https://example.com/",
    }
    base.update(kw)
    return Article(**base)  # type: ignore[arg-type]


def _msg(published: datetime) -> BriefingMessage:
    return BriefingMessage(
        title="t",
        importance="medium",
        category="other",
        summary="s",
        metadata={"published": published.isoformat()},
    )


class TestT1ResolvedPublishedPersisted:
    def test_placeholder_uses_extracted_published(self) -> None:
        art = _article(published_is_placeholder=True)
        assert resolve_persisted_published(art, _msg(PAGE_DATE)) == PAGE_DATE

    def test_not_placeholder_keeps_article_published(self) -> None:
        art = _article(published_is_placeholder=False)
        assert resolve_persisted_published(art, _msg(PAGE_DATE)) == INGESTED

    def test_no_msg_keeps_article_published(self) -> None:
        art = _article(published_is_placeholder=True)
        assert resolve_persisted_published(art, None) == INGESTED

    def test_unparsable_metadata_keeps_article_published(self) -> None:
        art = _article(published_is_placeholder=True)
        msg = BriefingMessage(
            title="t", importance="medium", category="other", summary="s",
            metadata={"published": "not-a-date"},
        )  # fmt: skip
        assert resolve_persisted_published(art, msg) == INGESTED

    def test_persist_writes_resolved_published(self, tmp_path: Path) -> None:
        repo = RunHistoryRepository(db_path=tmp_path / "t.db")
        run_id = repo.start_run(RunRecord(started_at=INGESTED, pipeline="x", dry_run=False))
        art = _article(published_is_placeholder=True)
        _persist_article_outcomes(
            outcomes=[
                {
                    "article_id": "a1",
                    "msg": _msg(PAGE_DATE),
                    "status": "posted",
                    "failure_reason": None,
                }  # fmt: skip
            ],
            articles_by_id={"a1": art},
            dedup_repo=repo,
            run_id=run_id,
        )
        rec = repo.get_article("a1")
        assert rec is not None and rec.published_at is not None
        assert rec.published_at.replace(tzinfo=UTC) == PAGE_DATE


def _record(posted_at: str) -> TweetRecord:
    return TweetRecord.model_validate(
        {
            "tweet_id": "1",
            "url": "https://x.com/u/status/1",
            "author_handle": "u",
            "author_name": "U",
            "posted_at": posted_at,
            "text": "x",
            "matched_theme": "A",
        }
    )


class TestT2GrokPostedAt:
    def test_subarticle_uses_posted_at(self) -> None:
        parent = _article()
        sub = grok_subarticle_source(
            parent, "https://x.com/u/status/1", tweet_id="1", posted_at="2026-11-15T01:02:03Z"
        )
        assert sub.published == datetime(2026, 11, 15, 1, 2, 3, tzinfo=UTC)

    def test_missing_posted_at_keeps_parent(self) -> None:
        parent = _article()
        sub = grok_subarticle_source(parent, "https://x.com/u/status/1", tweet_id="1")
        assert sub.published == INGESTED

    def test_unparsable_posted_at_keeps_parent(self) -> None:
        parent = _article()
        sub = grok_subarticle_source(
            parent, "https://x.com/u/status/1", tweet_id="1", posted_at="garbage"
        )
        assert sub.published == INGESTED

    def test_naive_posted_at_is_utc(self) -> None:
        parent = _article()
        sub = grok_subarticle_source(
            parent, "https://x.com/u/status/1", tweet_id="1", posted_at="2026-11-15T01:02:03"
        )
        assert sub.published == datetime(2026, 11, 15, 1, 2, 3, tzinfo=UTC)

    def test_anonymous_handle_branch_also_uses_posted_at(self) -> None:
        parent = _article()
        sub = grok_subarticle_source(
            parent, "https://example.com/not-x", tweet_id="9", posted_at="2026-11-15T01:02:03Z"
        )
        assert sub.published == datetime(2026, 11, 15, 1, 2, 3, tzinfo=UTC)


class TestT3Ransomware:
    def test_aware_offset_converted_to_utc(self) -> None:
        assert _parse_dt("2026-11-15T09:00:00+09:00") == datetime(2026, 11, 15, 0, 0)

    def test_naive_treated_as_utc(self) -> None:
        assert _parse_dt("2026-11-15 09:00:00") == datetime(2026, 11, 15, 9, 0)

    def test_z_suffix(self) -> None:
        assert _parse_dt("2026-11-15T09:00:00Z") == datetime(2026, 11, 15, 9, 0)

    def test_to_dt_aware_datetime_converted(self) -> None:
        aware = datetime(2026, 11, 15, 9, 0, tzinfo=UTC) + timedelta(hours=0)
        assert _to_dt(aware) == datetime(2026, 11, 15, 9, 0)


class TestT3TweetRecordPostedAt:
    def test_naive_posted_at_becomes_aware_utc(self) -> None:
        rec = _record("2026-11-15T01:02:03")
        dt = rec.posted_at_dt
        assert dt is not None and dt.tzinfo is not None
        assert dt == datetime(2026, 11, 15, 1, 2, 3, tzinfo=UTC)

    def test_offset_posted_at_comparable(self) -> None:
        dt = _record("2026-11-15T10:02:03+09:00").posted_at_dt
        assert dt is not None
        assert (INGESTED - dt).total_seconds() > 0  # 例外にならない


class _RecordingLog:
    """ログの記録だけを持つ代役 (本文は扱わない)。"""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, object]]] = []

    def info(self, event: str, **kw: object) -> None:
        self.events.append((event, kw))

    def warning(self, event: str, **kw: object) -> None:
        self.events.append((event, kw))


class TestT3FuturePublishedLog:
    def _feed(self) -> FeedDef:
        return FeedDef(name="f1", url="https://example.com/feed")

    def test_logs_future_beyond_one_hour(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # モジュールのロガーは最初の使用でキャッシュされ、capture_logs は実行順に依存する。
        # そのためロガーを差し替えて記録を見る
        rec = _RecordingLog()
        monkeypatch.setattr(direct_rss_source, "_log", rec)
        now = datetime(2026, 11, 16, 0, 0, tzinfo=UTC)
        arts = [
            _article(id="x1", published=now + timedelta(hours=8)),
            _article(id="x2", published=now + timedelta(minutes=30)),
            _article(id="x3", published=now - timedelta(hours=1)),
        ]
        n = log_future_published(self._feed(), arts, now=now)
        assert n == 1
        ev = [kw for name, kw in rec.events if name == "published_future"]
        assert len(ev) == 1
        assert ev[0]["feed"] == "f1" and ev[0]["count"] == 1
        assert ev[0]["max_diff_hours"] == 8.0
        # 値は変えない
        assert arts[0].published == now + timedelta(hours=8)

    def test_no_log_when_none_future(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rec = _RecordingLog()
        monkeypatch.setattr(direct_rss_source, "_log", rec)
        now = datetime(2026, 11, 16, 0, 0, tzinfo=UTC)
        n = log_future_published(self._feed(), [_article(published=now)], now=now)
        assert n == 0 and not rec.events
