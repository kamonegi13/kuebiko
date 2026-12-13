"""KEV の検知時刻の記録 (P0) の unit test。

KEV 入りを自分たちがいつ知ったか (observed_at) を残し、掲載日 (dateAdded) との差で検知の遅れを測る。
遅れは日単位 (dateAdded は日付だけ)。0 = 掲載と同じ UTC の日に検知。
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from src.cti.kev_observation import (
    LAST_REFRESH_WARN_HOURS,
    format_line,
    lag_days,
    new_entries,
    summarize,
)
from src.cti.kev_observation_store import fetch_lags, record_observations
from src.storage.run_history import RunHistoryRepository

NOW = datetime(2026, 12, 13, 5, 0, tzinfo=UTC)


def test_new_entries_are_cves_absent_from_previous_snapshot() -> None:
    prev = {"CVE-1": date(2026, 12, 1)}
    cur = {"CVE-1": date(2026, 12, 1), "CVE-2": date(2026, 12, 12)}
    assert new_entries(prev, cur) == [("CVE-2", date(2026, 12, 12))]


def test_new_entries_without_previous_snapshot_records_nothing() -> None:
    # 前回のスナップショットが無い (初回・壊れた cache) と、新規かどうか分からない。
    assert new_entries(None, {"CVE-2": date(2026, 12, 12)}) == []


def test_lag_days_counts_utc_dates() -> None:
    assert lag_days(date(2026, 12, 12), datetime(2026, 12, 12, 23, 0, tzinfo=UTC)) == 0
    assert lag_days(date(2026, 12, 11), datetime(2026, 12, 13, 1, 0, tzinfo=UTC)) == 2


def test_lag_days_unknown_added_date_is_none() -> None:
    assert lag_days(None, NOW) is None


def test_summarize_uses_nearest_rank_percentiles() -> None:
    s = summarize([0, 0, 0, 1, 1, 2, 3, 0, 0, 0])
    assert s.n == 10 and s.p50 == 0 and s.p95 == 3 and s.max == 3


def test_summarize_empty() -> None:
    s = summarize([])
    assert s.n == 0 and s.p50 is None and s.p95 is None and s.max is None


def test_line_warns_when_last_refresh_is_stale() -> None:
    old = NOW - timedelta(hours=LAST_REFRESH_WARN_HOURS + 1)
    line = format_line(summarize([0, 1]), last_refresh_at=old, now=NOW)
    assert line.startswith("⚠️")
    assert "最終取得" in line


def test_line_warns_when_last_refresh_unknown() -> None:
    assert format_line(summarize([]), last_refresh_at=None, now=NOW).startswith("⚠️")


def test_line_is_quiet_when_refresh_is_fresh() -> None:
    line = format_line(summarize([0, 0, 1]), last_refresh_at=NOW - timedelta(minutes=30), now=NOW)
    assert not line.startswith("⚠️")
    assert "3 件" in line and "p95 1" in line


# ---------- store ----------


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "kev.db")


def test_record_and_fetch_lags_roundtrip(repo: RunHistoryRepository) -> None:
    record_observations(
        repo,
        [("CVE-A", date(2026, 12, 12)), ("CVE-B", date(2026, 12, 10))],
        observed_at=datetime(2026, 12, 12, 20, 0, tzinfo=UTC),
    )
    lags = fetch_lags(repo, since=datetime(2026, 12, 1, tzinfo=UTC))
    assert sorted(lags) == [0, 2]


def test_record_is_idempotent_for_the_same_cve(repo: RunHistoryRepository) -> None:
    entry = [("CVE-A", date(2026, 12, 12))]
    record_observations(repo, entry, observed_at=datetime(2026, 12, 12, 20, 0, tzinfo=UTC))
    # 2 回目 (別の時刻) は上書きしない: 最初に知った時刻が検知の時刻。
    record_observations(repo, entry, observed_at=datetime(2026, 12, 13, 20, 0, tzinfo=UTC))
    assert fetch_lags(repo, since=datetime(2026, 12, 1, tzinfo=UTC)) == [0]


def test_fetch_lags_respects_since(repo: RunHistoryRepository) -> None:
    record_observations(
        repo, [("CVE-OLD", date(2026, 11, 1))], observed_at=datetime(2026, 11, 2, tzinfo=UTC)
    )
    assert fetch_lags(repo, since=datetime(2026, 12, 1, tzinfo=UTC)) == []
