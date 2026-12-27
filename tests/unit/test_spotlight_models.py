"""src/spotlight/models.py: schema round-trip テスト。"""

from __future__ import annotations

from datetime import UTC, datetime

from src.spotlight.models import KeyEvent, SpotlightRecord


def test_key_event_round_trip() -> None:
    ke = KeyEvent(
        article_id="a1",
        title="t",
        url="u",
        feed_title="f",
        importance="high",
        published_at="2026-05-24T00:00:00+00:00",
    )
    d = ke.model_dump()
    ke2 = KeyEvent.model_validate(d)
    assert ke2 == ke


def test_spotlight_record_defaults() -> None:
    now = datetime.now(UTC)
    r = SpotlightRecord(
        pir_id="pir_test",
        pir_title="Test PIR",
        period_type="weekly",
        period_start=now,
        period_end=now,
        headline="",
        outlook="",
    )
    assert r.key_events == []
    assert r.article_count == 0
    assert r.llm_model == ""
    assert r.generated_at is not None


def test_spotlight_with_key_events() -> None:
    now = datetime.now(UTC)
    events = [
        KeyEvent(article_id="a1", title="evt1"),
        KeyEvent(article_id="a2", title="evt2"),
    ]
    r = SpotlightRecord(
        pir_id="pir_china_apt",
        pir_title="China APT",
        period_type="weekly",
        period_start=now,
        period_end=now,
        headline="headline",
        outlook="outlook",
        key_events=events,
        article_count=5,
        llm_model="gemma4:26b",
    )
    assert len(r.key_events) == 2
    assert r.key_events[0].article_id == "a1"
    assert r.llm_model == "gemma4:26b"


def test_spotlight_caveats_unknowns_default_empty() -> None:
    """schema 整合 (2026-09-07): 旧データ互換 — 未指定は空 list。"""
    from datetime import UTC, datetime

    from src.spotlight.models import SpotlightRecord

    rec = SpotlightRecord(
        pir_id="p",
        pir_title="t",
        period_type="weekly",
        period_start=datetime.now(UTC),
        period_end=datetime.now(UTC),
        headline="h",
        outlook="o",
    )
    assert rec.caveats == []
    assert rec.unknowns == []
    rec2 = rec.model_copy(update={"caveats": ["単一ソース"], "unknowns": ["侵入経路"]})
    assert rec2.caveats == ["単一ソース"]


def test_summary_marks_stale(tmp_path: object) -> None:
    """AN-12: generated_at が 48 時間超なら is_stale=True、以内なら False。"""
    from datetime import timedelta
    from pathlib import Path

    from src.storage.run_history import RunHistoryRepository
    from src.ui.api.spotlight import _record_to_summary

    assert isinstance(tmp_path, Path)
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    repo = RunHistoryRepository(db_path=tmp_path / "spot.db")

    old_rec = SpotlightRecord(
        pir_id="pir_apt_leak",
        pir_title="APT Leak",
        period_type="rolling7",
        period_start=now - timedelta(days=10),
        period_end=now - timedelta(days=3),
        headline="old",
        outlook="old",
        generated_at=now - timedelta(hours=72),
    )
    stale_summary = _record_to_summary(old_rec, repo, frozenset(), now=now, matches_in_window=2)
    assert stale_summary.is_stale is True
    assert stale_summary.matches_in_window == 2

    fresh_rec = old_rec.model_copy(update={"generated_at": now - timedelta(hours=12)})
    fresh_summary = _record_to_summary(fresh_rec, repo, frozenset(), now=now)
    assert fresh_summary.is_stale is False
    assert fresh_summary.matches_in_window is None
