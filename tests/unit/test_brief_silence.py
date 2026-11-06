"""朝夕の日次ブリーフの沈黙検知 (BRIEF-SILENCE) のテスト。

fill-rate 監査から daily_brief_discord_text を外した後の、投稿が丸ごと止まった
場合の受け皿。予定時刻 + 猶予を過ぎても本文つきのブリーフが無ければ heartbeat に警告行を出す。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.scheduler.job_registry import JobDef
from src.ui.services.brief_silence import (
    BRIEF_SILENCE_GRACE_HOURS,
    BriefRecord,
    build_brief_silence_line,
    detect_missing_briefs,
)

_JST = timedelta(hours=9)


def _job(job_id: str, hour: int, *, enabled: bool = True) -> JobDef:
    return JobDef(
        id=job_id,
        kind="pipeline",
        title=job_id,
        description="x",
        enabled=enabled,
        schedule_type="cron",
        hour=hour,
        minute=30,
    )


def _jst(day: int, hour: int, minute: int = 0) -> datetime:
    """2026-11-<day> hour:minute JST を UTC の aware datetime で返す。"""
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC) - _JST


def _jobs() -> list[JobDef]:
    return [_job("morning-brief", 6), _job("evening-brief", 19)]


def _rec(slot: str, at: datetime, *, has_text: bool = True) -> BriefRecord:
    return BriefRecord(slot=slot, generated_at=at, has_text=has_text)


def test_flags_morning_when_nothing_posted_after_grace() -> None:
    now = _jst(6, 9, 0)  # 06:30 + 2h を過ぎた
    missing = detect_missing_briefs(_jobs(), [_rec("evening", _jst(5, 19, 45))], now=now)
    assert [m.slot for m in missing] == ["morning"]
    assert missing[0].scheduled_at == _jst(6, 6, 30)


def test_not_flagged_within_grace() -> None:
    now = _jst(6, 6, 30) + timedelta(hours=BRIEF_SILENCE_GRACE_HOURS) - timedelta(minutes=1)
    briefs = [_rec("morning", _jst(5, 6, 40)), _rec("evening", _jst(5, 19, 40))]
    assert detect_missing_briefs(_jobs(), briefs, now=now) == []


def test_not_flagged_when_text_brief_saved_after_schedule() -> None:
    now = _jst(6, 9, 0)
    briefs = [_rec("morning", _jst(6, 6, 45)), _rec("evening", _jst(5, 19, 45))]
    assert detect_missing_briefs(_jobs(), briefs, now=now) == []


def test_flagged_when_brief_has_no_text() -> None:
    now = _jst(6, 9, 0)
    briefs = [_rec("morning", _jst(6, 6, 45), has_text=False), _rec("evening", _jst(5, 19, 45))]
    assert [m.slot for m in detect_missing_briefs(_jobs(), briefs, now=now)] == ["morning"]


def test_yesterdays_brief_does_not_satisfy_today() -> None:
    now = _jst(6, 9, 0)
    briefs = [_rec("morning", _jst(5, 6, 45)), _rec("evening", _jst(5, 19, 45))]
    assert [m.slot for m in detect_missing_briefs(_jobs(), briefs, now=now)] == ["morning"]


def test_evening_checked_against_most_recent_due_occurrence() -> None:
    now = _jst(6, 22, 0)  # 夕 19:30 + 2h 経過
    briefs = [_rec("morning", _jst(6, 6, 45))]
    missing = detect_missing_briefs(_jobs(), briefs, now=now)
    assert [m.slot for m in missing] == ["evening"]
    assert missing[0].scheduled_at == _jst(6, 19, 30)


def test_before_morning_checks_previous_evening() -> None:
    now = _jst(6, 3, 0)
    missing = detect_missing_briefs(_jobs(), [_rec("morning", _jst(5, 6, 45))], now=now)
    assert [m.slot for m in missing] == ["evening"]
    assert missing[0].scheduled_at == _jst(5, 19, 30)


def test_disabled_job_is_not_flagged() -> None:
    jobs = [_job("morning-brief", 6, enabled=False), _job("evening-brief", 19, enabled=False)]
    assert detect_missing_briefs(jobs, [], now=_jst(6, 22, 0)) == []


def test_unknown_or_non_cron_job_is_skipped() -> None:
    assert detect_missing_briefs([], [], now=_jst(6, 22, 0)) == []
    interval = JobDef(
        id="morning-brief",
        kind="pipeline",
        title="x",
        description="x",
        schedule_type="interval",
        interval_minutes=60,
    )
    assert detect_missing_briefs([interval], [], now=_jst(6, 22, 0)) == []


class TestLine:
    def test_none_when_ok(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import src.ui.services.brief_silence as mod

        monkeypatch.setattr(mod, "_load_jobs", lambda: _jobs())
        monkeypatch.setattr(
            mod,
            "_load_briefs",
            lambda since: [_rec("morning", _jst(6, 6, 45)), _rec("evening", _jst(5, 19, 45))],
        )
        assert build_brief_silence_line(now=_jst(6, 9, 0)) is None

    def test_warning_line_when_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import src.ui.services.brief_silence as mod

        monkeypatch.setattr(mod, "_load_jobs", lambda: _jobs())
        monkeypatch.setattr(mod, "_load_briefs", lambda since: [_rec("evening", _jst(5, 19, 45))])
        line = build_brief_silence_line(now=_jst(6, 9, 0))
        assert line is not None
        assert "⚠️" in line
        assert "朝" in line
        assert "06:30" in line

    def test_flag_off_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import src.ui.services.brief_silence as mod

        monkeypatch.setenv("BRIEF_SILENCE_CHECK", "0")
        monkeypatch.setattr(mod, "_load_jobs", lambda: _jobs())
        monkeypatch.setattr(mod, "_load_briefs", lambda since: [])
        assert build_brief_silence_line(now=_jst(6, 9, 0)) is None

    def test_load_failure_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import src.ui.services.brief_silence as mod

        def boom() -> list[JobDef]:
            raise RuntimeError("db down")

        monkeypatch.setattr(mod, "_load_jobs", boom)
        assert build_brief_silence_line(now=_jst(6, 9, 0)) is None


def test_heartbeat_escalates_importance_on_brief_silence() -> None:
    from src.ui.services.source_health import build_heartbeat_text

    _t, body, importance = build_heartbeat_text(
        run_counts={"succeeded": 5},
        silent=[],
        feeds_total=10,
        brief_silence_line="⚠️日次ブリーフ未投稿: 朝 (予定 06:30 JST)",
    )
    assert "日次ブリーフ未投稿" in body
    assert importance == "medium"
