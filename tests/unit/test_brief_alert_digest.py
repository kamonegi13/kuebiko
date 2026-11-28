"""朝夕ブリーフの配信面の補い (``src/digest/brief_alert_digest.py``、監査 P7・P9) のテスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.digest import discord_brief
from src.digest.brief_alert_digest import (
    _AlertRow,
    collect_alert_digest,
    evening_listed,
    format_alert_block,
    group_alert_events,
    load_previous_evening_payload,
    split_already_listed,
)
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "brief.db")


def _add(
    repo: RunHistoryRepository,
    article_id: str,
    *,
    channel: str = "alert",
    jp: bool = True,
    hours_ago: float = 1.0,
    key: str | None = None,
) -> None:
    run_id = repo.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="x", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            title=f"事案 {article_id}",
            url=f"https://example.com/{article_id}",
            status="posted",
            importance="medium",
            category="breach",
            posted_channel=channel,
            victim_country_iso="JP" if jp else "US",
            dedup_key=key or article_id,
            created_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        )
    )


def _row(aid: str, *, jp: bool = True) -> _AlertRow:
    return _AlertRow(article_id=aid, title=f"題 {aid}", dedup_key=aid, is_japan=jp)


class TestGroupAlertEvents:
    def test_largest_event_comes_first(self) -> None:
        rows = [_row("n1"), _row("c1"), _row("c2"), _row("c3"), _row("n2", jp=False)]
        info = dict.fromkeys(("c1", "c2", "c3"), ("ev-chain", "委託先経由の漏えいの連鎖"))

        groups = group_alert_events(rows, info)

        assert groups[0] == {
            "event_id": "ev-chain",
            "headline": "委託先経由の漏えいの連鎖",
            "articles": 3,
            "is_japan": True,
        }
        assert [g["headline"] for g in groups[1:]] == ["題 n1", "題 n2"]


class TestCollectAlertDigest:
    def test_counts_and_top_events(self, repo: RunHistoryRepository) -> None:
        for i in range(4):
            _add(repo, f"a{i}")
        _add(repo, "v1", channel="vuln", jp=False)
        _add(repo, "j1", channel="japan_watch")
        _add(repo, "old", hours_ago=30)

        digest = collect_alert_digest(lookback_hours=24, db_path=repo.db_path)

        assert digest["counts"] == {"alert": 4, "vuln": 1, "japan_watch": 1}
        assert len(digest["events"]) == 3
        assert digest["event_total"] == 4


class TestFormatAlertBlock:
    def test_counts_line_always_and_items(self) -> None:
        digest: dict[str, Any] = {
            "counts": {"alert": 25, "vuln": 3, "japan_watch": 10},
            "events": [{"headline": "連鎖", "articles": 20, "is_japan": True}],
            "event_total": 4,
        }

        text = format_alert_block(digest)

        assert (
            text.splitlines()[0]
            == "📨 **速報で配信** alert 25 件 · vuln 3 件 · 日本関連の注視 10 件"
        )
        assert "・🇯🇵 連鎖 (alert 20 件)" in text
        assert "…他 3 事象" in text
        assert format_alert_block(digest, with_items=False).count("\n") == 0

    def test_zero_counts_still_render(self) -> None:
        text = format_alert_block({"counts": {}, "events": [], "event_total": 0})
        assert "alert 0 件" in text


class TestEveningSkip:
    def test_split_by_article_and_event(self) -> None:
        keep, drop = split_already_listed(["a1", "a2", "a3"], {"a2": ("ev1", "h")}, {"a1"}, {"ev1"})
        assert keep == ["a3"]
        assert drop == ["a1", "a2"]

    def test_evening_listed_reads_payload(self) -> None:
        payload = {"high_threats": {"items": [{"article_id": "a1", "event_id": "ev1"}]}}
        assert evening_listed(payload) == ({"a1"}, {"ev1"})
        assert evening_listed(None) == (set(), set())

    def test_load_previous_evening_payload(self, repo: RunHistoryRepository) -> None:
        repo.record_daily_brief(
            run_id=None,
            slot="evening",
            period_label="p",
            title="t",
            bluf="",
            summary="s",
            section_count=0,
            sources=[],
            payload={"high_threats": {"items": [{"article_id": "a1"}]}},
            generated_at=datetime.now(UTC) - timedelta(hours=11),
        )

        payload = load_previous_evening_payload(db_path=repo.db_path)

        assert payload is not None
        assert evening_listed(payload)[0] == {"a1"}


class TestComposeWithFlags:
    _PAYLOAD: dict[str, Any] = {
        "high_threats": {
            "total": 1,
            "evening_skipped": 2,
            "items": [{"article_id": "x", "title": "高脅威の題", "category_label": "APT"}],
        },
        "other_channels": {"alert": 25, "japan_watch": 10},
        "alert_digest": {
            "counts": {"alert": 25, "vuln": 0, "japan_watch": 10},
            "events": [{"headline": "連鎖", "articles": 20, "is_japan": True}],
            "event_total": 1,
        },
    }

    def test_flag_off_keeps_old_text(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("BRIEF_ALERT_BLOCK", raising=False)

        text = discord_brief.compose_morning(self._PAYLOAD, base_url=None).text

        assert "速報で配信" not in text

    def test_flag_on_adds_alert_block_and_skip_note(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("BRIEF_ALERT_BLOCK", "1")

        text = discord_brief.compose_morning(self._PAYLOAD, base_url=None).text

        assert "📨 **速報で配信** alert 25 件" in text
        assert "・🇯🇵 連鎖 (alert 20 件)" in text
        assert "別のチャンネル" not in text  # 件数が重なる行は出さない
        assert "(前夜の夕ブリーフで既報の 2 件は省略)" in text

    def test_shadow_does_not_change_text(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("BRIEF_ALERT_BLOCK", "shadow")

        text = discord_brief.compose_morning(self._PAYLOAD, base_url=None).text

        assert "速報で配信" not in text
