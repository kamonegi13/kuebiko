"""low の国内の漏えい・事案にも深刻度の軸を取る (``AXES_LOW_JP_BREACH``、監査 P11) のテスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from src.cti.importance_v2_inline import axes_eligible, classify_axes_inline
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.ui.services.severity_axes_job import pending_articles


class TestEligibility:
    def test_off_keeps_low_ineligible(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("AXES_LOW_JP_BREACH", raising=False)
        assert axes_eligible("low", "breach", "JP") is False

    @pytest.mark.parametrize(
        ("importance", "category", "country", "expected"),
        [
            ("low", "breach", "JP", True),
            ("low", "incident", "jp", True),
            ("low", "breach", "US", False),
            ("low", "vulnerability", "JP", False),
            ("low", "breach", "", False),
            ("medium", "breach", "US", True),
        ],
    )
    def test_on_adds_low_jp_breach(
        self,
        monkeypatch: pytest.MonkeyPatch,
        importance: str,
        category: str,
        country: str,
        expected: bool,
    ) -> None:
        monkeypatch.setenv("AXES_LOW_JP_BREACH", "1")
        assert axes_eligible(importance, category, country) is expected

    async def test_shadow_logs_without_calling_llm(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AXES_LOW_JP_BREACH", "shadow")

        def _boom() -> None:
            raise AssertionError("LLM を呼ばない")

        monkeypatch.setattr("src.cti.importance_v2_inline._axes_llm", _boom)
        with capture_logs() as logs:
            result = await classify_axes_inline(
                "t", "s", importance="low", category="breach", victim_country="JP", article_id="a"
            )

        assert result == (None, "")
        assert any(e["event"] == "axes_low_jp_breach_shadow" for e in logs)


class TestHourlyJob:
    @pytest.fixture
    def repo(self, tmp_path: Path) -> RunHistoryRepository:
        r = RunHistoryRepository(db_path=tmp_path / "axes.db")
        run_id = r.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="x", dry_run=False))
        for aid, imp, iso in (
            ("jp_low", "low", "JP"),
            ("us_low", "low", "US"),
            ("med", "medium", None),
        ):
            r.add_article(
                ArticleRecord(
                    run_id=run_id,
                    article_id=aid,
                    title=aid,
                    url=f"https://example.com/{aid}",
                    status="posted",
                    importance=imp,
                    category="breach",
                    victim_country_iso=iso,
                    created_at=datetime.now(UTC) - timedelta(hours=1),
                )
            )
        return r

    def test_off_picks_only_high_medium(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("AXES_LOW_JP_BREACH", raising=False)
        assert {a for a, _, _ in pending_articles(repo, cap=10)} == {"med"}

    def test_on_adds_low_jp_breach(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AXES_LOW_JP_BREACH", "1")
        assert {a for a, _, _ in pending_articles(repo, cap=10)} == {"med", "jp_low"}
