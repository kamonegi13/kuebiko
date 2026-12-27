"""ホスト監視状態 → M3 所見写像 (src/ops/host_findings.py) の単体テスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from src.ops.finding_runner import MONITORS
from src.ops.host_findings import check_host
from src.storage.run_history import RunHistoryRepository


def test_maps_checks_to_keys(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "host_f.db")
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    now_ep = int(now.timestamp())

    checks_path = tmp_path / "checks.json"
    pause_path = tmp_path / "maintenance_pause.json"
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()

    checks_path.write_text(
        json.dumps(
            {
                "checked_at_epoch": now_ep - 60,
                "checks": {
                    "ollama": {"status": "fail", "detail": "down"},
                    "ollama_settings": {"status": "warn", "detail": "num_parallel=0"},
                    "disk": {"status": "warn", "detail": "free=120GB"},
                    "checkout": {"status": "warn", "detail": "dirty"},
                    "backup": {"status": "fail", "detail": "missing"},
                    "offsite": {"status": "warn", "detail": "age=40h"},
                    "deploy_stamp": {"status": "warn", "detail": "public=5h"},
                    # webhooks は check_host が所見にしない (webhooks monitor の専任)
                    "webhooks": {"status": "fail", "detail": "ops"},
                },
            }
        ),
        encoding="utf-8",
    )
    pause_path.write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": now_ep - 4 * 3600,
                "until_epoch": now_ep + 600,
                "reason": "eval",
            }
        ),
        encoding="utf-8",
    )
    (backups_dir / "rehearsal_ok.json").write_text(
        json.dumps({"ts_epoch": now_ep - 45 * 86400}), encoding="utf-8"
    )
    (backups_dir / "rehearsal_fail.json").write_text(
        json.dumps({"ts_epoch": now_ep - 3600, "reason": "row_shortfall"}), encoding="utf-8"
    )

    findings = check_host(
        repo,
        now,
        checks_path=checks_path,
        pause_path=pause_path,
        backups_dir=backups_dir,
    )
    assert findings is not None
    by_key = {f.key: f for f in findings}
    assert by_key["host.ollama_down"].severity == "critical"
    assert by_key["host.ollama_settings"].severity == "warn"
    assert by_key["host.disk_low"].severity == "warn"
    assert by_key["host.checkout_drift"].severity == "warn"
    assert by_key["host.maintenance_long"].severity == "warn"
    assert by_key["backup.failed"].severity == "critical"
    assert by_key["backup.offsite_stale"].severity == "warn"
    assert by_key["backup.rehearsal_stale"].severity == "warn"
    assert by_key["backup.rehearsal_failed"].severity == "critical"
    assert by_key["site.deploy_stale"].severity == "warn"
    assert "host.webhook_missing" not in by_key
    assert "host.watchdog_stale" not in by_key


def test_missing_and_stale_and_corrupt_checks_json(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "host_f2.db")
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    now_ep = int(now.timestamp())
    checks_path = tmp_path / "checks.json"
    pause_path = tmp_path / "pause.json"
    backups_dir = tmp_path / "backups"

    # Missing -> host.watchdog_stale
    res_missing = check_host(
        repo, now, checks_path=checks_path, pause_path=pause_path, backups_dir=backups_dir
    )
    assert res_missing is not None
    assert [f.key for f in res_missing] == ["host.watchdog_stale"]

    # Stale (>30 min) -> host.watchdog_stale
    checks_path.write_text(
        json.dumps({"checked_at_epoch": now_ep - 3600, "checks": {}}), encoding="utf-8"
    )
    res_stale = check_host(
        repo, now, checks_path=checks_path, pause_path=pause_path, backups_dir=backups_dir
    )
    assert res_stale is not None
    assert [f.key for f in res_stale] == ["host.watchdog_stale"]

    # Corrupt JSON -> None (既存所見を解消しない)
    checks_path.write_text("{corrupt", encoding="utf-8")
    assert (
        check_host(
            repo, now, checks_path=checks_path, pause_path=pause_path, backups_dir=backups_dir
        )
        is None
    )


def test_host_monitor_registered_in_monitors() -> None:
    assert any(m.name == "host" for m in MONITORS)
