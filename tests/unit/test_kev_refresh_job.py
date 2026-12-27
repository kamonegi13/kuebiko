"""KEV の毎時更新ジョブ (P0): 前回との差を記録し、失敗でチェーンを止めないことの unit test。"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from src.cti.kev_observation_store import fetch_lags
from src.storage.run_history import RunHistoryRepository
from src.ui.services import kev_refresh_job as job

AT = datetime(2026, 12, 13, 5, 0, tzinfo=UTC)


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "kev.db")


def _patch_kev(
    monkeypatch: pytest.MonkeyPatch,
    *,
    before: dict[str, date | None] | None,
    after: dict[str, date | None],
) -> list[int]:
    ages: list[int] = []
    monkeypatch.setattr(job, "read_kev_snapshot", lambda: before)

    def refresh(max_age_seconds: int) -> int:
        ages.append(max_age_seconds)
        return len(after)

    monkeypatch.setattr(job, "refresh_kev_catalog", refresh)
    monkeypatch.setattr(job, "get_kev_added_dates", lambda: after)
    return ages


def test_records_only_cves_that_are_new_since_the_previous_snapshot(
    monkeypatch: pytest.MonkeyPatch, repo: RunHistoryRepository
) -> None:
    ages = _patch_kev(
        monkeypatch,
        before={"CVE-1": date(2026, 12, 1)},
        after={"CVE-1": date(2026, 12, 1), "CVE-2": date(2026, 12, 12)},
    )
    out = job.refresh_and_record(repo, now=AT)
    assert out == {"total": 2, "new": 1, "recorded": 1}
    assert ages == [job.HOURLY_MAX_AGE_SECONDS]  # 毎時取りに行く (24h の TTL ではない)
    assert fetch_lags(repo, since=datetime(2026, 12, 1, tzinfo=UTC)) == [1]


def test_nothing_recorded_without_previous_snapshot(
    monkeypatch: pytest.MonkeyPatch, repo: RunHistoryRepository
) -> None:
    _patch_kev(monkeypatch, before=None, after={"CVE-2": date(2026, 12, 12)})
    assert job.refresh_and_record(repo, now=AT)["new"] == 0


def test_hourly_entry_swallows_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> dict[str, int]:
        raise RuntimeError("network down")

    monkeypatch.setattr(job, "refresh_and_record", boom)
    out = asyncio.run(job.run_kev_refresh_hourly())
    assert out["total"] == 0
    assert out["new"] == 0
    assert out["recorded"] == 0
    assert "network down" in str(out.get("error", ""))
