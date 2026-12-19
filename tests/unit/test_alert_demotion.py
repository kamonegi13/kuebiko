"""src.cti.alert_demotion のテスト (R1b: 法執行発表の降格)。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.cti.alert_demotion import (
    DEMOTED_CHANNEL,
    AlertDemotionResult,
    maybe_demote_alert,
)
from src.cti.law_enforcement_gate import GATE_ENV as LAW_GATE_ENV
from src.storage.run_history import RunHistoryRepository
from src.tools.discord_publisher import BriefingMessage


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "demotion.db")


def _now() -> datetime:
    return datetime.now(UTC)


def _make_msg(title: str = "t", summary: str = "s") -> BriefingMessage:
    return BriefingMessage(
        title=title,
        bluf="",
        importance="high",
        category="apt",
        summary=summary,
        metadata={},
    )


async def _demote(
    msg: BriefingMessage,
    *,
    repo: RunHistoryRepository,
    article_id: str = "a2",
) -> AlertDemotionResult | None:
    return await maybe_demote_alert(
        msg,
        article_url=f"https://example.com/{article_id}",
        article_id=article_id,
        category="apt",
        feed_title="feed",
        published_at=_now(),
        embedding=None,
        config=object(),  # type: ignore[arg-type]
        dedup_repo=repo,
    )


class TestMaybeDemoteAlert:
    @pytest.mark.asyncio
    async def test_returns_none_when_gate_disabled(
        self, monkeypatch: pytest.MonkeyPatch, repo: RunHistoryRepository
    ) -> None:
        monkeypatch.delenv(LAW_GATE_ENV, raising=False)
        msg = _make_msg(title="FBI、ハッキング基盤を無力化")
        result = await _demote(msg, repo=repo)
        assert result is None

    @pytest.mark.asyncio
    async def test_law_enforcement_gate_demotes_on_keyword(
        self, monkeypatch: pytest.MonkeyPatch, repo: RunHistoryRepository
    ) -> None:
        monkeypatch.setenv(LAW_GATE_ENV, "1")

        msg = _make_msg(title="FBI、中国系ハッキング基盤を無力化")
        result = await _demote(msg, repo=repo)
        assert result is not None
        assert result.reason == "law_enforcement_announcement"

    @pytest.mark.asyncio
    async def test_law_enforcement_gate_skips_when_not_announcement(
        self, monkeypatch: pytest.MonkeyPatch, repo: RunHistoryRepository
    ) -> None:
        monkeypatch.setenv(LAW_GATE_ENV, "1")

        msg = _make_msg(title="新しいゼロデイが広く悪用中")
        result = await _demote(msg, repo=repo)
        assert result is None


def test_demoted_channel_is_watch() -> None:
    assert DEMOTED_CHANNEL == "watch"
