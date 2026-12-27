"""Tests for GET /api/v1/health-status collection age & maintenance fields (JB-01 / JB-02)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.ops import maintenance_pause as mp
from src.storage.records import RunRecord
from src.storage.run_history import RunHistoryRepository
from src.ui.api import pages


@pytest.mark.asyncio
async def test_collection_age_from_latest_rss_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "run_history.db"
    repo = RunHistoryRepository(db_path=db)
    now = datetime.now(UTC)

    # Older succeeded run (45m ago) -> should be selected
    t_ok = now - timedelta(minutes=45)
    repo.start_run(
        RunRecord(
            started_at=t_ok,
            pipeline="direct-rss-fetch",
            dry_run=False,
            triggered_by="scheduler",
            status="succeeded",
        )
    )
    # Newer dry-run (5m ago) -> must be ignored
    repo.start_run(
        RunRecord(
            started_at=now - timedelta(minutes=5),
            pipeline="direct-rss-fetch",
            dry_run=True,
            triggered_by="manual",
            status="succeeded",
        )
    )
    # Newer failed run (2m ago) -> must be ignored
    repo.start_run(
        RunRecord(
            started_at=now - timedelta(minutes=2),
            pipeline="direct-rss-fetch",
            dry_run=False,
            triggered_by="scheduler",
            status="failed",
        )
    )

    marker = tmp_path / "maintenance_pause.json"
    until_dt = now + timedelta(minutes=30)
    marker.write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": int(now.timestamp()),
                "until_epoch": int(until_dt.timestamp()),
                "reason": "eval",
                "token": "tok",
                "stopped_jobs": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(mp, "DEFAULT_PAUSE_PATH", marker)
    monkeypatch.setattr(pages, "RunHistoryRepository", lambda: RunHistoryRepository(db_path=db))

    async def _fake_checks(_cfg: Any) -> list[Any]:
        return []

    monkeypatch.setattr(pages, "load_app_config", lambda: object())
    monkeypatch.setattr(pages, "run_all_checks", _fake_checks)
    pages._health_status_cache.invalidate()

    res = await pages.health_status()
    col = res["collection"]
    assert col["last_success_at"] == t_ok.isoformat()
    assert 44 <= col["age_minutes"] <= 46
    assert col["maintenance_until"] is not None

    # load_error branch also carries collection
    def _boom() -> Any:
        raise RuntimeError("cfg boom")

    monkeypatch.setattr(pages, "load_app_config", _boom)
    pages._health_status_cache.invalidate()
    res_err = await pages.health_status()
    assert res_err["load_error"] == "cfg boom"
    assert res_err["collection"]["age_minutes"] in (44, 45, 46)


@pytest.mark.asyncio
async def test_reports_missing_webhooks(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.tools.channel_registry import ChannelDef

    fake_channels = (
        ChannelDef(
            id="alert",
            label="Alert",
            webhook_env_key="DISCORD_WEBHOOK_ALERT",
            enabled=True,
            push=True,
        ),
        ChannelDef(
            id="watch",
            label="Watch",
            webhook_env_key="DISCORD_WEBHOOK_WATCH",
            enabled=True,
            push=False,
        ),
        ChannelDef(
            id="ops", label="Ops", webhook_env_key="DISCORD_WEBHOOK_OPS", enabled=True, push=True
        ),
        ChannelDef(
            id="off", label="Off", webhook_env_key="DISCORD_WEBHOOK_OFF", enabled=False, push=True
        ),
    )

    class _Cfg:
        discord_webhooks = {"ops": "https://discord.example/ops"}

    async def _fake_checks(_cfg: Any) -> list[Any]:
        return []

    monkeypatch.setattr(pages, "load_app_config", lambda: _Cfg())
    monkeypatch.setattr(pages, "run_all_checks", _fake_checks)
    monkeypatch.setattr("src.tools.channel_registry.load_channels", lambda **_k: fake_channels)
    monkeypatch.setattr(
        "src.tools.channel_registry.resolve_webhooks",
        lambda builtin, **_k: dict(builtin),
    )
    pages._health_status_cache.invalidate()

    res = await pages.health_status()
    # alert is enabled+push=True and missing URL; watch is push=False; off is disabled; ops ok
    assert res["webhooks_missing"] == ["alert"]
