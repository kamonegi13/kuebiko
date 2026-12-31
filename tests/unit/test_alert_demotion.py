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
    async def test_law_enforcement_gate_demotes_on_keyword(
        self, repo: RunHistoryRepository
    ) -> None:
        msg = _make_msg(title="FBI、中国系ハッキング基盤を無力化")
        result = await _demote(msg, repo=repo)
        assert result is not None
        assert result.reason == "law_enforcement_announcement"

    @pytest.mark.asyncio
    async def test_law_enforcement_gate_skips_when_not_announcement(
        self, repo: RunHistoryRepository
    ) -> None:
        msg = _make_msg(title="新しいゼロデイが広く悪用中")
        result = await _demote(msg, repo=repo)
        assert result is None

    @pytest.mark.asyncio
    async def test_claimed_only_is_demoted_from_alert(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ALERT_DEMOTION_V2", "1")
        msg = _make_msg(title="ランサムウェア集団が被害を主張").model_copy(
            update={"metadata": {"severity_axes": {"confirmation": "claimed_only"}}}
        )
        result = await _demote(msg, repo=repo)
        assert result is not None
        assert result.reason == "claimed_only_alert_forbidden"

    @pytest.mark.asyncio
    async def test_same_event_cooldown_demotes_duplicate_without_material_change(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.storage.run_history import ArticleRecord, RunRecord

        monkeypatch.setenv("ALERT_DEMOTION_V2", "1")
        now = _now()
        run_id = repo.start_run(
            RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
        )
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id="a1",
                title="既報の重要事案",
                url="https://example.com/a1",
                feed_title="Feed",
                importance="high",
                category="vuln",
                status="posted",
                posted_channel="alert",
                dedup_key="ev-dup-key",
                routing_severity="S2",
                routing_jp="affected",
                created_at=now,
            )
        )
        msg_dup = _make_msg(title="続報の重要事案").model_copy(
            update={
                "metadata": {
                    "dedup_key": "ev-dup-key",
                    "routing_severity": "S2",
                    "routing_jp": "affected",
                }
            }
        )
        res_dup = await _demote(msg_dup, repo=repo, article_id="a2")
        assert res_dup is not None
        assert res_dup.reason == "same_event_cooldown_suppressed"

        # 重大変化 (S2 -> S3 / KEV 追加) があれば追報を許可
        msg_esc = _make_msg(title="KEV 追加で深刻度上昇").model_copy(
            update={
                "metadata": {
                    "dedup_key": "ev-dup-key",
                    "routing_severity": "S3",
                    "routing_severity_basis": "kev",
                    "routing_jp": "affected",
                }
            }
        )
        res_esc = await _demote(msg_esc, repo=repo, article_id="a3")
        assert res_esc is None


def test_demoted_channel_is_watch() -> None:
    assert DEMOTED_CHANNEL == "watch"
