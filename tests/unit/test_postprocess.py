"""Tests for src/pipeline/postprocess.py ops notification unification (JB-16)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from src.main import PipelineRunResult
from src.pipeline.postprocess import _maybe_post_system_notification
from src.storage.run_history import RunHistoryRepository


@pytest.mark.asyncio
async def test_notice_is_persisted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "run_history.db")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("READ_ONLY", raising=False)
    monkeypatch.delenv("CTI_DISABLE_OPS_NOTIFY", raising=False)

    class _Cfg:
        discord_webhooks = {"ops": "https://discord.example/ops-webhook"}

    post_mock = AsyncMock(return_value=None)
    monkeypatch.setattr("src.config_loader.load_app_config", lambda: _Cfg())
    monkeypatch.setattr(
        "src.tools.channel_registry.resolve_webhooks",
        lambda builtin, **_k: dict(builtin),
    )
    monkeypatch.setattr("src.tools.discord_publisher.DiscordPublisher.post", post_mock)

    result = PipelineRunResult(
        total_fetched=3,
        skipped_dup=0,
        summarized=2,
        posted=1,
        marked_read=0,
        errors=["art-1: boom"],
        dry_run=False,
    )
    sent = await _maybe_post_system_notification(
        {},
        "direct-rss-fetch",
        result,
        run_id=42,
        dedup_repo=repo,
    )
    assert sent is True
    assert post_mock.await_count == 1

    notices = repo.list_ops_notices(limit=10)
    assert len(notices) == 1
    assert notices[0]["sent"] is True
    assert notices[0]["importance"] == "high"
    assert "direct-rss-fetch" in notices[0]["title"]
    assert "@here" in notices[0]["body"]


def test_no_direct_ops_publisher_lookup_in_src() -> None:
    src_root = Path(__file__).resolve().parents[2] / "src"
    offenders: list[str] = []
    for path in sorted(src_root.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if 'publishers.get("ops")' in text or "publishers.get('ops')" in text:
            offenders.append(path.relative_to(src_root.parent).as_posix())
    assert offenders == [], (
        f"Direct ops publisher lookup found (must use post_ops_message): {offenders}"
    )
