"""Tests for bespoke scheduler job attachment and maintenance pause handling (JB-01)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.ops import maintenance_pause as mp
from src.storage.run_history import RunHistoryRepository
from src.ui.app import _register_bespoke_jobs


class _StubScheduler:
    def __init__(self) -> None:
        self.attached: dict[str, Callable[[], Awaitable[Any]]] = {}

    def attach_periodic(
        self,
        job_id: str,
        fn: Callable[[], Awaitable[Any]],
        *,
        interval_minutes: int,
        offset_minutes: int = 0,
    ) -> None:
        _ = interval_minutes, offset_minutes
        self.attached[job_id] = fn

    def attach_daily(
        self,
        job_id: str,
        fn: Callable[[], Awaitable[Any]],
        *,
        hour: int,
        minute: int = 0,
        day_of_week: str | None = None,
    ) -> None:
        _ = hour, minute, day_of_week
        self.attached[job_id] = fn


@pytest.mark.asyncio
async def test_paused_scheduled_job_records_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "maintenance_pause.json"
    now = datetime.now(UTC)
    marker.write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": int(now.timestamp()),
                "until_epoch": int((now + timedelta(hours=1)).timestamp()),
                "reason": "gpu-eval",
                "token": "tok",
                "stopped_jobs": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(mp, "DEFAULT_PAUSE_PATH", marker)

    repo = RunHistoryRepository(db_path=tmp_path / "run_history.db")
    sched = _StubScheduler()
    _register_bespoke_jobs(sched, repo)  # type: ignore[arg-type]

    # Regular bespoke job is skipped and recorded as "skipped maintenance"
    assert "ransomware-live-ingest" in sched.attached
    await sched.attached["ransomware-live-ingest"]()
    last = repo.get_job_last_runs()
    assert "ransomware-live-ingest" in last
    assert last["ransomware-live-ingest"]["status"] == "succeeded"
    assert last["ransomware-live-ingest"]["detail"] == "skipped maintenance"

    # Exempt job (daily-heartbeat) is NOT skipped by maintenance pause
    called: list[str] = []

    async def _fake_hb() -> None:
        called.append("hb")

    monkeypatch.setattr("src.ui.services.source_health.run_daily_heartbeat", _fake_hb)
    sched2 = _StubScheduler()
    _register_bespoke_jobs(sched2, repo)  # type: ignore[arg-type]
    await sched2.attached["daily-heartbeat"]()
    assert called == ["hb"]


@pytest.mark.asyncio
async def test_start_failure_is_failed_not_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pipeline 段の開始失敗は skipped でなく failed として記録される (M2 移行 3)。"""
    from src.scheduler.job_registry import JobDef
    from src.storage.records import RunRecord

    repo = RunHistoryRepository(db_path=tmp_path / "pipe_step.db")
    chain_job = JobDef(
        id="hourly-collect",
        kind="chain",
        title="c",
        description="d",
        schedule_type="interval",
        interval_minutes=60,
        steps=("direct-rss-fetch",),
    )
    rss_job = JobDef(
        id="direct-rss-fetch",
        kind="pipeline",
        title="rss",
        description="d",
        max_runtime_minutes=5,
        schedule_type="interval",
        interval_minutes=60,
    )
    monkeypatch.setattr("src.scheduler.job_registry.load_jobs", lambda: [chain_job, rss_job])

    async def _fail_start(
        name: str, *, deadline: float | None = None, on_skip: Callable[[str], None] | None = None
    ) -> int | None:
        _ = name, deadline
        if on_skip is not None:
            on_skip("start_failed")
        return None

    sched = _StubScheduler()
    _register_bespoke_jobs(sched, repo, run_pipeline=_fail_start)  # type: ignore[arg-type]
    await sched.attached["hourly-collect"]()

    with repo._connect() as conn:
        step = conn.execute(
            "SELECT status, outcome, reason FROM job_last_run WHERE job_id = 'direct-rss-fetch'"
        ).fetchone()
        chain = conn.execute(
            "SELECT status, outcome FROM job_last_run WHERE job_id = 'hourly-collect'"
        ).fetchone()
    assert step is not None
    assert step["status"] == "failed"
    assert step["outcome"] == "failed"
    assert step["reason"] == "start_failed"
    assert chain is not None and chain["outcome"] == "failed"

    # partial_failure -> degraded with counts; 0 fetched -> empty; succeeded -> ok with counts
    now = datetime.now(UTC)
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="direct-rss-fetch", dry_run=False, status="running")
    )
    repo.finish_run(
        run_id,
        status="partial_failure",
        finished_at=now,
        total_fetched=10,
        summarized=7,
        posted=5,
        marked_read=0,
        error_count=1,
        note="one feed timeout",
    )

    async def _return_run(
        name: str, *, deadline: float | None = None, on_skip: Callable[[str], None] | None = None
    ) -> int | None:
        _ = name, deadline, on_skip
        return run_id

    sched2 = _StubScheduler()
    _register_bespoke_jobs(sched2, repo, run_pipeline=_return_run)  # type: ignore[arg-type]
    await sched2.attached["hourly-collect"]()

    with repo._connect() as conn:
        step2 = conn.execute(
            "SELECT status, outcome, reason, counts_json FROM job_last_run"
            " WHERE job_id = 'direct-rss-fetch'"
        ).fetchone()
    assert step2 is not None
    assert step2["status"] == "partial_failure"
    assert step2["outcome"] == "degraded"
    assert json.loads(step2["counts_json"]) == {"fetched": 10, "posted": 5, "summarized": 7}
