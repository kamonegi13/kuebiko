"""Tests for channel filtering in src.ui.api.articles_feed (SF-29)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository
from src.tools import channel_registry
from src.ui.api import articles_feed


def _make_client(repo: RunHistoryRepository) -> TestClient:
    app = FastAPI()
    app.state.repo = repo
    app.include_router(articles_feed.articles_feed_api)
    return TestClient(app)


def _seed_articles(repo: RunHistoryRepository, channels: list[str]) -> None:
    run_id = repo.start_run(
        RunRecord(
            started_at=datetime(2026, 12, 27, 0, 0, tzinfo=UTC), pipeline="rss", dry_run=False
        )
    )
    now = datetime(2026, 12, 27, 1, 0, tzinfo=UTC)
    for i, ch in enumerate(channels):
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id=f"rss:ch-{ch}-{i}",
                url=f"https://example.invalid/{ch}/{i}",
                title=f"Title {ch}",
                feed_title="FeedA",
                importance="high",
                category="vulnerability" if ch == "vuln" else "breach",
                status="posted",
                posted_channel=ch,
                created_at=now,
                published_at=now,
            )
        )


def test_every_registry_channel_filters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SF-29: every registry channel id (including vuln/ops) filters strictly to that channel."""
    repo = RunHistoryRepository(db_path=tmp_path / "run_history.db")
    reg_channels = (
        *channel_registry.BUILTIN_CHANNELS,
        channel_registry.ChannelDef(
            id="vuln",
            label="脆弱性",
            webhook_env_key="DISCORD_WEBHOOK_VULN",
            order=2,
        ),
    )
    monkeypatch.setattr(channel_registry, "load_channels", lambda **_kw: reg_channels)

    ch_ids = [c.id for c in reg_channels]
    _seed_articles(repo, ch_ids)
    client = _make_client(repo)

    for cid in ch_ids:
        resp = client.get(f"/api/v1/articles?channel={cid}&since_hours=0&limit=50")
        assert resp.status_code == 200, f"channel={cid}: {resp.text}"
        arts = resp.json()["articles"]
        assert len(arts) == 1, f"channel={cid} got {len(arts)}"
        assert all(a["posted_channel"] == cid for a in arts)


def test_unknown_channel_is_rejected(tmp_path: Path) -> None:
    """SF-29: unknown channel parameter returns HTTP 400 instead of returning all rows."""
    repo = RunHistoryRepository(db_path=tmp_path / "run_history.db")
    _seed_articles(repo, ["alert", "watch"])
    client = _make_client(repo)

    resp = client.get("/api/v1/articles?channel=no_such_channel&since_hours=0&limit=50")
    assert resp.status_code == 400
    assert resp.json() == {"detail": "unknown channel"}
