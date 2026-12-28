"""ジョブ自動リカバリ watchdog (src/scheduler/job_recovery.py) の unit test。

判定は純関数 decide() に集約されている — 全分岐 (healthy/retry/defer/give_up/skip) と
cadence 導出・heavy 帯衝突を検証する。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.scheduler.job_recovery import (
    RECOVERY_MAX_ATTEMPTS,
    decide,
    heavy_window_conflict,
    job_cadence,
)
from src.scheduler.job_registry import JobDef

NOW = datetime(2026, 7, 19, 12, 0, tzinfo=UTC)


def _daily(job_id: str = "morning-brief", **kw: object) -> JobDef:
    return JobDef(
        id=job_id,
        kind="pipeline",
        title="t",
        description="d",
        schedule_type="cron",
        hour=6,
        minute=30,
        **kw,  # type: ignore[arg-type]
    )


def _weekly(job_id: str = "weekly-status-synthesis") -> JobDef:
    return JobDef(
        id=job_id,
        kind="pipeline",
        title="t",
        description="d",
        schedule_type="cron",
        day_of_week="mon",
        hour=2,
        minute=45,
    )


def _base_kwargs() -> dict[str, object]:
    return {
        "now": NOW,
        "last_success_at": NOW - timedelta(days=2),  # 日次としては stale
        "has_ever_run": True,
        "last_attempt_at": NOW - timedelta(hours=2),
        "attempts_in_window": 0,
        "busy": False,
        "next_fire_at": NOW + timedelta(hours=12),
        "heavy_conflict": False,
    }


class TestCadence:
    def test_daily_weekly_monthly(self) -> None:
        assert job_cadence(_daily()) == "daily"
        assert job_cadence(_weekly()) == "weekly"
        monthly = JobDef(
            id="monthly-status-synthesis",
            kind="pipeline",
            title="t",
            description="d",
            schedule_type="cron",
            day="1",
            hour=3,
            minute=0,
        )
        assert job_cadence(monthly) == "monthly"

    def test_interval_and_reactive_excluded(self) -> None:
        interval = JobDef(
            id="direct-rss-fetch",
            kind="pipeline",
            title="t",
            description="d",
            schedule_type="interval",
            interval_minutes=60,
        )
        assert job_cadence(interval) is None
        reactive = JobDef(
            id="auto-trigger-synthesis",
            kind="reactive",
            title="t",
            description="d",
            schedule_type="reactive",
            debounce_hours=6.0,
        )
        assert job_cadence(reactive) is None


class TestDecide:
    def test_healthy_within_period(self) -> None:
        kw = _base_kwargs() | {"last_success_at": NOW - timedelta(hours=20)}
        assert decide(_daily(), **kw).action == "healthy"  # type: ignore[arg-type]

    def test_stale_triggers_retry(self) -> None:
        d = decide(_daily(), **_base_kwargs())  # type: ignore[arg-type]
        assert d.action == "retry"

    def test_weekly_grace_respected(self) -> None:
        # 7日+6h 以内はまだ healthy (発火予定直後の誤検知防止)
        kw = _base_kwargs() | {"last_success_at": NOW - timedelta(days=7, hours=3)}
        assert decide(_weekly(), **kw).action == "healthy"  # type: ignore[arg-type]
        kw = _base_kwargs() | {"last_success_at": NOW - timedelta(days=7, hours=7)}
        assert decide(_weekly(), **kw).action == "retry"  # type: ignore[arg-type]

    def test_busy_defers(self) -> None:
        kw = _base_kwargs() | {"busy": True}
        assert decide(_daily(), **kw).action == "defer"  # type: ignore[arg-type]

    def test_heavy_conflict_defers(self) -> None:
        kw = _base_kwargs() | {"heavy_conflict": True}
        assert decide(_daily(), **kw).action == "defer"  # type: ignore[arg-type]

    def test_spacing_defers(self) -> None:
        kw = _base_kwargs() | {"last_attempt_at": NOW - timedelta(minutes=10)}
        assert decide(_daily(), **kw).action == "defer"  # type: ignore[arg-type]

    def test_attempt_cap_gives_up(self) -> None:
        kw = _base_kwargs() | {"attempts_in_window": RECOVERY_MAX_ATTEMPTS}
        assert decide(_daily(), **kw).action == "give_up"  # type: ignore[arg-type]

    def test_natural_fire_near_skips(self) -> None:
        kw = _base_kwargs() | {"next_fire_at": NOW + timedelta(minutes=30)}
        assert decide(_daily(), **kw).action == "skip"  # type: ignore[arg-type]

    def test_never_ran_skipped(self) -> None:
        kw = _base_kwargs() | {"has_ever_run": False, "last_success_at": None}
        assert decide(_daily(), **kw).action == "skip"  # type: ignore[arg-type]

    def test_disabled_skipped(self) -> None:
        job = _daily().model_copy(update={"enabled": False})
        assert decide(job, **_base_kwargs()).action == "skip"  # type: ignore[arg-type]

    def test_never_succeeded_but_has_run_retries(self) -> None:
        # 一度走って失敗だけしたジョブ (last_success=None) は回復対象
        kw = _base_kwargs() | {"last_success_at": None}
        assert decide(_daily(), **kw).action == "retry"  # type: ignore[arg-type]


class TestHeavyConflict:
    def test_overlap_with_active_heavy(self) -> None:
        heavy = JobDef(
            id="weekly-status-synthesis",
            kind="pipeline",
            title="t",
            description="d",
            heavy=True,
            max_runtime_minutes=25,
            schedule_type="cron",
            day_of_week="sun",
            hour=12,
            minute=10,
        )
        target = _daily("morning-brief", max_runtime_minutes=8)
        # 2026-07-19 は日曜。12:00 開始の再実行 [12:00,12:08] は heavy [12:10,12:35] と非重複?
        # → 12:08 <= 12:10 なので非衝突。12:05 開始の帯 (h=12:00) なら衝突を確認する
        now_jst = datetime(2026, 7, 19, 12, 5)  # naive JST 相当でよい (hour/minute のみ使用)
        heavy_at_noon = heavy.model_copy(update={"minute": 0})
        assert heavy_window_conflict(target, [target, heavy_at_noon], now_jst) is True

    def test_wrong_weekday_no_conflict(self) -> None:
        heavy = JobDef(
            id="weekly-status-synthesis",
            kind="pipeline",
            title="t",
            description="d",
            heavy=True,
            max_runtime_minutes=25,
            schedule_type="cron",
            day_of_week="mon",
            hour=12,
            minute=0,
        )
        target = _daily("morning-brief")
        now_jst = datetime(2026, 7, 19, 12, 5)  # 日曜 — mon の heavy は非 active
        assert heavy_window_conflict(target, [target, heavy], now_jst) is False


class TestTimeoutRetry:
    """timeout で失敗した当日の日次ジョブは、昨日の成功があっても再実行する (11-05)。"""

    def _kw(self, **over: object) -> dict[str, object]:
        kw = _base_kwargs()
        kw["last_success_at"] = NOW - timedelta(hours=20)  # 昨日の成功 = 従来は healthy
        kw.update(over)
        return kw

    def test_default_ignores_timeout_failure(self) -> None:
        assert decide(_daily(), **self._kw()).action == "healthy"  # type: ignore[arg-type]

    def test_timeout_failure_triggers_retry(self) -> None:
        kw = self._kw(timeout_failed_since_success=True)
        assert decide(_daily(), **kw).action == "retry"  # type: ignore[arg-type]

    def test_does_not_retry_when_busy_or_recent_attempt(self) -> None:
        busy = self._kw(timeout_failed_since_success=True, busy=True)
        assert decide(_daily(), **busy).action == "defer"  # type: ignore[arg-type]
        recent = self._kw(
            timeout_failed_since_success=True, last_attempt_at=NOW - timedelta(minutes=10)
        )
        assert decide(_daily(), **recent).action == "defer"  # type: ignore[arg-type]

    def test_weekly_unaffected(self) -> None:
        kw = self._kw(timeout_failed_since_success=True, last_success_at=NOW - timedelta(days=2))
        assert decide(_weekly(), **kw).action == "healthy"  # type: ignore[arg-type]

    def test_cap_still_applies(self) -> None:
        kw = self._kw(timeout_failed_since_success=True, attempts_in_window=RECOVERY_MAX_ATTEMPTS)
        assert decide(_daily(), **kw).action == "give_up"  # type: ignore[arg-type]


def test_degraded_is_not_retried(tmp_path: Path) -> None:
    """outcome='degraded' の bespoke ジョブは成功扱いとなり自動再実行されない (M2)。"""
    from src.scheduler.job_outcome import JobOutcome, legacy_status
    from src.scheduler.job_recovery import _job_history
    from src.storage.run_history import RunHistoryRepository

    db = tmp_path / "recovery_outcome.db"
    repo = RunHistoryRepository(db_path=db)
    job = JobDef(
        id="daily-maintenance",
        kind="bespoke",
        title="t",
        description="d",
        schedule_type="cron",
        hour=3,
        minute=0,
    )
    degraded = JobOutcome("degraded", counts={"purge_errors": 1}, reason="partial")
    repo.record_job_run(
        job.id,
        status=legacy_status(degraded),
        detail="partial",
        when=NOW - timedelta(hours=2),
        outcome=degraded,
    )

    last_ok, has_run, last_attempt = _job_history(job, db)
    assert has_run is True
    assert last_ok is not None
    assert last_attempt is not None

    d = decide(
        job,
        now=NOW,
        last_success_at=last_ok,
        has_ever_run=has_run,
        last_attempt_at=last_attempt,
        attempts_in_window=0,
        busy=False,
        next_fire_at=NOW + timedelta(hours=20),
        heavy_conflict=False,
    )
    assert d.action == "healthy"


@pytest.mark.asyncio
async def test_recovery_passes_scheduled_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pipeline ジョブの自動復旧は本来の予定時刻を scheduled_for で trigger_now へ渡す (JB-03)。"""
    from unittest.mock import AsyncMock, MagicMock

    from src.scheduler import job_recovery as jr
    from src.storage.run_history import RunHistoryRepository, RunRecord

    db = tmp_path / "rec_sched.db"
    repo = RunHistoryRepository(db_path=db)
    # 30 時間前の成功 → stale で retry 対象
    fixed_now = datetime(2026, 12, 27, 15, 0, tzinfo=UTC)  # 2026-12-28 00:00 JST
    old_ok = fixed_now - timedelta(hours=30)
    rid = repo.start_run(RunRecord(started_at=old_ok, pipeline="evening-brief", dry_run=False))
    repo.finish_run(
        rid,
        finished_at=old_ok,
        status="succeeded",
        total_fetched=1,
        summarized=1,
        posted=1,
        error_count=0,
    )

    evening = JobDef(
        id="evening-brief",
        kind="pipeline",
        title="夕ブリーフ",
        description="evening",
        schedule_type="cron",
        hour=19,
        minute=30,
    )

    class _FixedDT(datetime):
        @classmethod
        def now(cls, tz: object = None) -> _FixedDT:
            dt = fixed_now if tz is UTC else fixed_now.astimezone(tz)  # type: ignore[arg-type]
            return cls.fromtimestamp(dt.timestamp(), tz=dt.tzinfo)

    monkeypatch.setattr(jr, "datetime", _FixedDT)
    monkeypatch.setattr(jr, "load_jobs", lambda: [evening])
    monkeypatch.setattr(jr, "_attempts", {})
    monkeypatch.setattr(jr, "_notify", AsyncMock())
    monkeypatch.setattr(jr, "is_running", lambda _jid: False)

    sched = MagicMock()
    sched.next_run_at.return_value = fixed_now + timedelta(hours=19)

    await jr.run_job_recovery(sched, db)

    sched.trigger_now.assert_called_once()
    args, kwargs = sched.trigger_now.call_args
    assert args == ("evening-brief",)
    assert kwargs["source"] == "recovery"
    # 2026-12-27 19:30 JST = 2026-12-27 10:30 UTC
    assert kwargs["scheduled_for"] == datetime(2026, 12, 27, 10, 30, tzinfo=UTC)


@pytest.mark.asyncio
async def test_superseded_brief_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """夕版は次の朝版の予定時刻を過ぎていれば起動せず superseded を 1 回だけ記録する (JB-03)。"""
    from unittest.mock import AsyncMock, MagicMock

    from src.scheduler import job_recovery as jr
    from src.storage.run_history import RunHistoryRepository, RunRecord

    db = tmp_path / "rec_superseded.db"
    repo = RunHistoryRepository(db_path=db)
    # 2026-12-28 08:00 JST (2026-12-27 23:00 UTC): 06:30 の朝版を過ぎた後
    fixed_now = datetime(2026, 12, 27, 23, 0, tzinfo=UTC)
    old_ok = fixed_now - timedelta(hours=36)
    rid = repo.start_run(RunRecord(started_at=old_ok, pipeline="evening-brief", dry_run=False))
    repo.finish_run(
        rid,
        finished_at=old_ok,
        status="succeeded",
        total_fetched=1,
        summarized=1,
        posted=1,
        error_count=0,
    )

    morning = JobDef(
        id="morning-brief",
        kind="pipeline",
        title="朝ブリーフ",
        description="morning",
        schedule_type="cron",
        hour=6,
        minute=30,
    )
    evening = JobDef(
        id="evening-brief",
        kind="pipeline",
        title="夕ブリーフ",
        description="evening",
        schedule_type="cron",
        hour=19,
        minute=30,
    )

    class _FixedDT(datetime):
        @classmethod
        def now(cls, tz: object = None) -> _FixedDT:
            dt = fixed_now if tz is UTC else fixed_now.astimezone(tz)  # type: ignore[arg-type]
            return cls.fromtimestamp(dt.timestamp(), tz=dt.tzinfo)

    monkeypatch.setattr(jr, "datetime", _FixedDT)
    monkeypatch.setattr(jr, "load_jobs", lambda: [morning, evening])
    monkeypatch.setattr(jr, "_attempts", {})
    monkeypatch.setattr(jr, "_notify", AsyncMock())
    monkeypatch.setattr(jr, "is_running", lambda _jid: False)

    sched = MagicMock()
    sched.next_run_at.return_value = fixed_now + timedelta(hours=11)

    decisions = await jr.run_job_recovery(sched, db)
    sched.trigger_now.assert_not_called()
    by_id = {d.job_id: d for d in decisions}
    assert by_id["evening-brief"].action == "skip"
    assert "superseded" in by_id["evening-brief"].reason

    # job_last_run に outcome=skipped, reason=superseded が記録され、2 回目は重複書き込みしない
    with repo._connect() as conn:  # noqa: SLF001
        row = conn.execute(
            "SELECT status, outcome, reason, detail FROM job_last_run"
            " WHERE job_id = 'evening-brief'"
        ).fetchone()
        assert row is not None
        assert row["status"] == "succeeded"
        assert row["outcome"] == "skipped"
        assert row["reason"] == "superseded"
        assert "2026-12-27T10:30:00+00:00" in str(row["detail"])
        before_log = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM job_run_log WHERE job_id = 'evening-brief'"
            ).fetchone()["n"]
        )

    await jr.run_job_recovery(sched, db)
    with repo._connect() as conn:  # noqa: SLF001
        after_log = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM job_run_log WHERE job_id = 'evening-brief'"
            ).fetchone()["n"]
        )
    assert after_log == before_log
