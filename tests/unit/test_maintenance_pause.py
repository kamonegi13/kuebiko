"""Tests for src/ops/maintenance_pause.py (JB-01 / M4)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.ops.maintenance_pause import MAX_PAUSE_SECONDS, active_pause


def test_expired_marker_is_inactive(tmp_path: Path) -> None:
    marker = tmp_path / "maintenance_pause.json"
    now = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    since = int((now - timedelta(hours=2)).timestamp())
    until = int((now - timedelta(seconds=1)).timestamp())
    marker.write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": since,
                "until_epoch": until,
                "reason": "eval",
                "token": "t1",
                "stopped_jobs": [],
            }
        ),
        encoding="utf-8",
    )
    assert active_pause(now, marker) is None

    # Broken JSON also returns None without raising
    marker.write_text("{broken json", encoding="utf-8")
    assert active_pause(now, marker) is None


def test_until_is_capped(tmp_path: Path) -> None:
    marker = tmp_path / "maintenance_pause.json"
    since_dt = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    since = int(since_dt.timestamp())
    # Request 24h pause -> must be capped to since + 14400s (4h)
    until = int((since_dt + timedelta(hours=24)).timestamp())
    marker.write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": since,
                "until_epoch": until,
                "reason": "long-eval",
                "token": "t2",
                "stopped_jobs": [],
            }
        ),
        encoding="utf-8",
    )
    info = active_pause(since_dt + timedelta(hours=1), marker)
    assert info is not None
    assert info.reason == "long-eval"
    assert info.until == datetime.fromtimestamp(since + MAX_PAUSE_SECONDS, tz=UTC)
    # After 4h cap expires -> inactive
    assert active_pause(since_dt + timedelta(hours=5), marker) is None
