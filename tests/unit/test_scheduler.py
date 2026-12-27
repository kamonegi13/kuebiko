"""BriefingScheduler の skip/misfire/dangling/heavy_window 記録テスト (M2 移行 2)。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.scheduler import job_running
from src.scheduler.scheduler import BriefingScheduler, _guarded
from src.storage.run_history import RunHistoryRepository


@pytest.mark.asyncio
async def test_guarded_skip_calls_recorder() -> None:
    called = False
    skips: list[tuple[str, str]] = []

    async def _fn() -> None:
        nonlocal called
        called = True

    job_running._RUNNING["demo-job"] = datetime.now(UTC)
    try:
        wrapped = _guarded("demo-job", _fn, on_skip=lambda j, r: skips.append((j, r)))
        await wrapped()
    finally:
        job_running._RUNNING.pop("demo-job", None)

    assert not called
    assert skips == [("demo-job", "already_running")]


def test_misfire_listener_calls_on_skip() -> None:
    skips: list[tuple[str, str]] = []
    sched = BriefingScheduler(on_skip=lambda j, r: skips.append((j, r)))
    sched._handle_job_missed(SimpleNamespace(job_id="daily-heartbeat"))
    assert skips == [("daily-heartbeat", "misfire")]


def test_fail_dangling_job_runs_appends_interrupted_to_log(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "dangling.db")
    repo.mark_job_running("hourly-upkeep")

    n = repo.fail_dangling_job_runs()
    assert n == 1

    with repo._connect() as conn:
        last = conn.execute(
            "SELECT status, outcome, reason FROM job_last_run WHERE job_id = 'hourly-upkeep'"
        ).fetchone()
        log = conn.execute(
            "SELECT status, outcome, reason FROM job_run_log WHERE job_id = 'hourly-upkeep'"
        ).fetchone()
    assert last is not None and log is not None
    assert last["status"] == "failed"
    assert last["outcome"] == "failed"
    assert last["reason"] == "interrupted"
    assert log["status"] == "failed"
    assert log["outcome"] == "failed"
    assert log["reason"] == "interrupted"


@pytest.mark.asyncio
async def test_heavy_window_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """重い帯の抑止は JobOutcome('skipped', reason='heavy_window') で記録される (JB-19)。"""
    from src.ui import app as ui_app

    class _StubSched:
        def __init__(self) -> None:
            self.attached: dict[str, object] = {}

        def attach_periodic(self, jid: str, fn: object, **_k: object) -> None:
            self.attached[jid] = fn

        def attach_daily(self, jid: str, fn: object, **_k: object) -> None:
            self.attached[jid] = fn

    monkeypatch.setattr(ui_app, "_collection_suppressed_now", lambda _sid: True)
    repo = RunHistoryRepository(db_path=tmp_path / "heavy.db")
    sched = _StubSched()
    ui_app._register_bespoke_jobs(sched, repo)  # type: ignore[arg-type]

    assert "hourly-upkeep" in sched.attached
    upkeep = sched.attached["hourly-upkeep"]
    assert callable(upkeep)
    await upkeep()

    with repo._connect() as conn:
        row = conn.execute(
            "SELECT outcome, reason FROM job_last_run WHERE job_id = 'hourly-upkeep'"
        ).fetchone()
        step_row = conn.execute(
            "SELECT outcome, reason FROM job_run_log WHERE job_id = 'kev-refresh-hourly' LIMIT 1"
        ).fetchone()
    assert row is not None and row["outcome"] == "skipped"
    assert step_row is not None
    assert step_row["outcome"] == "skipped"
    assert step_row["reason"] == "heavy_window"
