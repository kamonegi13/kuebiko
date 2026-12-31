"""Phase 0-06: batch_set_jobs_enabled / batch-toggle API / compact_config_versions 単体テスト。"""

from __future__ import annotations

import urllib.error
from pathlib import Path

import pytest

from src.scheduler.job_batch import batch_set_jobs_enabled
from src.scheduler.job_registry import (
    JOBS_KEY,
    load_jobs,
    seed_jobs_if_absent,
)
from src.storage.config_store import compact_config_versions, list_history, save_config


def test_compact_config_versions_keeps_latest_and_protected(tmp_path: Path) -> None:
    db = tmp_path / "cfg.db"
    save_config("job_schedules", {"v": 1}, note="初期 seed", db_path=db)
    for i in range(2, 65):
        note = "manual revert to 10" if i == 15 else f"prod_pause auto {i}"
        save_config("job_schedules", {"v": i}, note=note, db_path=db)

    dry = compact_config_versions("job_schedules", keep_latest=10, dry_run=True, db_path=db)
    assert dry == 64 - 10 - 2  # keep latest 10 + v1 + v15(revert)
    assert len(list_history("job_schedules", limit=200, db_path=db)) == 64

    deleted = compact_config_versions("job_schedules", keep_latest=10, dry_run=False, db_path=db)
    assert deleted == dry
    rem = list_history("job_schedules", limit=200, db_path=db)
    versions = {r.version for r in rem}
    assert len(rem) == 12
    assert 1 in versions
    assert 15 in versions
    assert set(range(55, 65)).issubset(versions)


def test_batch_set_jobs_enabled_single_version_write(tmp_path: Path) -> None:
    db = tmp_path / "jobs.db"
    seed_jobs_if_absent(db_path=db)
    jobs = load_jobs(db_path=db)
    targets = [j.id for j in jobs[:3]]
    before = len(list_history(JOBS_KEY, limit=100, db_path=db))

    updated = batch_set_jobs_enabled(
        dict.fromkeys(targets, False), note="prod_pause test", db_path=db
    )
    assert len(updated) == 3
    assert all(not j.enabled for j in updated)
    after = len(list_history(JOBS_KEY, limit=100, db_path=db))
    assert after == before + 1  # single atomic version write

    with pytest.raises(KeyError):
        batch_set_jobs_enabled({"nonexistent_job_xyz": False}, db_path=db)


def test_pause_jobs_batch_fallback_on_404() -> None:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/gpu_window"))
    import pause_jobs as pj

    plan = [pj.PlanItem("job-a", "stop", "enabled"), pj.PlanItem("job-b", "stop", "enabled")]
    calls: list[tuple[str, bool]] = []

    def per_job(jid: str, enabled: bool, _confirm: bool) -> None:
        calls.append((jid, enabled))

    def batch_404(_jobs: dict[str, bool], _confirm: bool, _note: str) -> None:
        raise urllib.error.HTTPError("http://x", 404, "Not Found", {}, None)  # type: ignore[arg-type]

    stopped: list[str] = []
    pj._stop_all(plan, per_job, stopped, lambda: None, batch_toggle=batch_404)
    assert stopped == ["job-a", "job-b"]
    assert calls == [("job-a", False), ("job-b", False)]

    calls.clear()
    batch_calls: list[dict[str, bool]] = []

    def batch_ok(jobs: dict[str, bool], _confirm: bool, _note: str) -> None:
        batch_calls.append(dict(jobs))

    failed = pj.restore_all(stopped, per_job, batch_toggle=batch_ok)
    assert failed == []
    assert batch_calls == [{"job-b": True, "job-a": True}]
    assert calls == []
