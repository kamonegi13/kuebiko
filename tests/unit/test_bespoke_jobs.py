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
