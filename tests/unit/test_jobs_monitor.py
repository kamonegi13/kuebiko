"""定期ジョブ・チェーン段の M3 監視テスト (JB-20 / jobs.*)。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.ops import maintenance_pause as mp
from src.ops.monitors.jobs import check_jobs
from src.scheduler.job_outcome import JobOutcome, legacy_status
from src.scheduler.job_registry import JobDef
from src.storage.run_history import RunHistoryRepository


def _chain_and_steps() -> list[JobDef]:
    return [
        JobDef(
            id="hourly-upkeep",
            kind="chain",
            title="毎時保守",
            description="",
            schedule_type="interval",
            interval_minutes=60,
            enabled=True,
            steps=("step-good", "step-stale"),
        ),
        JobDef(
            id="step-good",
            kind="bespoke",
            title="正常段",
            description="",
            schedule_type="interval",
            interval_minutes=60,
            enabled=False,
        ),
        JobDef(
            id="step-stale",
            kind="bespoke",
            title="停滞段",
            description="",
            schedule_type="interval",
            interval_minutes=60,
            enabled=False,
        ),
    ]


def test_step_without_good_run_is_reported(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "jobs_stale.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)

    # 10h 前に M2 記録あり (8h 履歴条件を満たす) + step-good は 1h 前にも ok
    ok = JobOutcome("ok")
    repo.record_job_run(
        "step-good", status=legacy_status(ok), when=now - timedelta(hours=10), outcome=ok
    )
    repo.record_job_run(
        "step-good", status=legacy_status(ok), when=now - timedelta(hours=1), outcome=ok
    )
    # step-stale は 10h 前が最後
    repo.record_job_run(
        "step-stale", status=legacy_status(ok), when=now - timedelta(hours=10), outcome=ok
    )

    findings = check_jobs(repo, now, jobs=_chain_and_steps())
    assert findings is not None
    keys = {f.key for f in findings}
    assert "jobs.stale:step-stale" in keys
    assert "jobs.stale:step-good" not in keys


def test_skips_do_not_count_as_good(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "jobs_skip.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)

    ok = JobOutcome("ok")
    skp = JobOutcome("skipped", reason="heavy_window")
    repo.record_job_run(
        "step-good", status=legacy_status(ok), when=now - timedelta(hours=10), outcome=ok
    )
    repo.record_job_run(
        "step-good", status=legacy_status(ok), when=now - timedelta(hours=1), outcome=ok
    )
    # step-stale は直近に skipped しかない → 良い実行と数えないので stale になる
    repo.record_job_run(
        "step-stale", status=legacy_status(skp), when=now - timedelta(hours=1), outcome=skp
    )

    findings = check_jobs(repo, now, jobs=_chain_and_steps())
    assert findings is not None
    keys = {f.key for f in findings}
    assert "jobs.stale:step-stale" in keys


def test_failed_consecutive_degraded_and_maintenance_pause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "jobs_misc.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    deg = JobOutcome("degraded", reason="partial")
    fail = JobOutcome("failed", reason="boom")
    for h in (3, 2, 1):
        repo.record_job_run(
            "step-good", status=legacy_status(deg), when=now - timedelta(hours=h), outcome=deg
        )
    repo.record_job_run(
        "step-stale", status=legacy_status(fail), when=now - timedelta(hours=1), outcome=fail
    )

    findings = check_jobs(repo, now, jobs=_chain_and_steps())
    assert findings is not None
    keys = {f.key for f in findings}
    assert "jobs.failed:step-stale" in keys
    assert "jobs.degraded:step-good" in keys

    # 保守停止中は None (判定保留)
    marker = tmp_path / "maintenance_pause.json"
    marker.write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": int((now - timedelta(minutes=5)).timestamp()),
                "until_epoch": int((now + timedelta(hours=1)).timestamp()),
                "reason": "eval",
                "token": "t",
                "stopped_jobs": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(mp, "DEFAULT_PAUSE_PATH", marker)
    assert check_jobs(repo, now, jobs=_chain_and_steps()) is None
