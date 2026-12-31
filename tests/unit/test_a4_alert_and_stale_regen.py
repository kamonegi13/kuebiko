"""Step A4 (1E: alert_demotion / claimed_only / cooldown / stale_regen 変化判定) の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.config_loader import AppConfig
from src.cti.alert_demotion import ALERT_DEMOTION_V2_ENV, maybe_demote_alert
from src.cti.claimed_only_guard import CLAIMED_ONLY_PREFIX
from src.cti.event_alert_cooldown import (
    AlertSnapshot,
    detect_material_changes,
    evaluate_same_event_cooldown,
    find_prior_alert_for_event,
)
from src.eventnews.stale_regen import should_skip_solo_non_lane_prose
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.tools.discord_publisher import BriefingMessage


def _msg(title: str, metadata: dict[str, Any]) -> BriefingMessage:
    return BriefingMessage(
        title=title,
        summary="summary",
        importance="high",
        category="breach",
        bluf="",
        metadata=metadata,
    )


class TestAlertDemotionV2Fixes:
    @pytest.mark.asyncio
    async def test_reads_underscore_severity_axes_and_routing_snapshot_when_v2_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(ALERT_DEMOTION_V2_ENV, "1")
        cfg = AppConfig()
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)

        # 非日本の claimed_only -> watch へ降格 + 接頭辞 (japan_watch へ汚染しない)
        m_foreign = _msg(
            "LockBit claims ForeignCorp",
            {
                "_severity_axes": {"confirmation": "claimed_only"},
                "routing_snapshot": {"severity": "S3", "jp": "none", "severity_basis": "axes"},
            },
        )
        res_f = await maybe_demote_alert(
            m_foreign,
            article_url="https://example.com/f",
            article_id="f1",
            category="breach",
            feed_title="News",
            published_at=now,
            embedding=None,
            config=cfg,
            dedup_repo=None,
        )
        assert res_f is not None
        assert res_f.target_channel == "watch"
        assert res_f.prefixed_title is not None
        assert res_f.prefixed_title.startswith(CLAIMED_ONLY_PREFIX)

        # 日本関連の claimed_only -> japan_watch へ降格 + 接頭辞
        m_jp = _msg(
            "LockBit claims TokyoCorp",
            {
                "_severity_axes": {"confirmation": "claimed_only"},
                "routing_snapshot": {"severity": "S3", "jp": "targeted", "severity_basis": "axes"},
            },
        )
        res_jp = await maybe_demote_alert(
            m_jp,
            article_url="https://example.com/j",
            article_id="j1",
            category="breach",
            feed_title="News",
            published_at=now,
            embedding=None,
            config=cfg,
            dedup_repo=None,
        )
        assert res_jp is not None
        assert res_jp.target_channel == "japan_watch"
        assert res_jp.prefixed_title is not None
        assert res_jp.prefixed_title.startswith(CLAIMED_ONLY_PREFIX)

    @pytest.mark.asyncio
    async def test_shadow_mode_logs_only_without_demoting(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(ALERT_DEMOTION_V2_ENV, "shadow")
        cfg = AppConfig()
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
        m = _msg(
            "LockBit claims ForeignCorp",
            {"_severity_axes": {"confirmation": "claimed_only"}},
        )
        res = await maybe_demote_alert(
            m,
            article_url="https://example.com/f",
            article_id="f1",
            category="breach",
            feed_title="News",
            published_at=now,
            embedding=None,
            config=cfg,
            dedup_repo=None,
        )
        assert res is None


class TestCooldownC5MaterialChanges:
    def test_exploitation_escalation_and_unknown_confirmation_semantics(self) -> None:
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
        # PoC -> 実悪用開始は追報許可 (C5)
        prior_poc = AlertSnapshot(
            severity="S2", confirmation="confirmed", exploitation="poc", posted_at=now
        )
        curr_itw = AlertSnapshot(
            severity="S2", confirmation="confirmed", exploitation="in_the_wild"
        )
        dec = evaluate_same_event_cooldown(prior_poc, curr_itw, now=now + timedelta(hours=12))
        assert dec.allow_push is True
        assert any("exploitation_up" in c for c in dec.material_changes)

        # unknown/空 -> confirmed は大量再送防止のため昇格扱いしない (C5)
        prior_unk = AlertSnapshot(severity="S3", confirmation="", posted_at=now)
        curr_conf = AlertSnapshot(severity="S3", confirmation="confirmed")
        assert detect_material_changes(prior_unk, curr_conf) == ()

        # claimed_only -> confirmed は明確な格上げとして許可 (C5)
        prior_cl = AlertSnapshot(severity="S3", confirmation="claimed_only", posted_at=now)
        assert "confirmation_up:claimed_only->confirmed" in detect_material_changes(
            prior_cl, curr_conf
        )

    def test_find_prior_searches_demoted_channels_and_reads_real_confirmation(
        self, tmp_path: Path
    ) -> None:
        repo = RunHistoryRepository(tmp_path / "cd.db")
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
        run_id = repo.start_run(
            RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
        )
        # 前回は japan_watch に降格投稿された claimed_only 記事
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id="prev-1",
                title=f"{CLAIMED_ONLY_PREFIX} Example Corp leak",
                url="https://example.com/1",
                feed_title="News",
                importance="medium",
                category="breach",
                status="posted",
                posted_channel="japan_watch",
                dedup_key="dk-example",
                routing_severity="S3",
                routing_jp="targeted",
                created_at=now - timedelta(hours=4),
            )
        )
        prior = find_prior_alert_for_event(
            repo, article_id="curr-2", dedup_key="dk-example", now=now
        )
        assert prior is not None
        assert prior.confirmation == "claimed_only"
        # 続報で confirmed になったら昇格追報が許可される!
        curr = AlertSnapshot(severity="S3", confirmation="confirmed", jp="targeted")
        dec = evaluate_same_event_cooldown(prior, curr, now=now)
        assert dec.allow_push is True


class TestStaleRegenH3ChangeBased:
    def test_unclassified_lanes_none_is_fail_open_to_prose(self) -> None:
        assert should_skip_solo_non_lane_prose(n_members=1, lanes=None) is False
        assert should_skip_solo_non_lane_prose(n_members=1, lanes=()) is True

    def test_stale_event_rows_uses_timestamp_comparison_not_sticky_state(
        self, tmp_path: Path
    ) -> None:
        repo = RunHistoryRepository(tmp_path / "stale.db")
        t0 = datetime(2026, 12, 30, 10, 0, tzinfo=UTC)
        t1 = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 30, 14, 0, tzinfo=UTC)

        run_id = repo.start_run(
            RunRecord(started_at=t0, pipeline="test", dry_run=False, triggered_by="manual")
        )
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id="a1",
                title="T1",
                url="https://ex/1",
                feed_title="F",
                importance="high",
                category="breach",
                status="posted",
                created_at=t0,
            )
        )
        repo.create_event_item(
            item_id="ev-1",
            origin="live",
            importance="high",
            first_reported_at=t0,
            last_reported_at=t2,
            independent_sources=1,
        )
        repo.add_event_member(
            item_id="ev-1",
            article_id="a1",
            joined_at=t0,
            contributed_new_facts=True,
            join_signal="split_seed",
        )
        repo.record_event_version(
            item_id="ev-1",
            version=1,
            generated_at=t1,
            model="m",
            prompt_version="v8",
            headline="H1",
            body_json="{}",
            new_facts_json="[]",
            verified_at=t1,
            dropped_lines=0,
            repaired_ids=0,
        )
        repo.update_event_item("ev-1", {"current_version": 1})

        # v1 (t1) より前の split_seed (t0) なので was_split は False (再生成ループにならない!)
        rows_before = repo.stale_event_rows(active_since=t0 - timedelta(days=1))
        assert len(rows_before) == 1
        assert rows_before[0].was_split is False
        assert rows_before[0].has_correction is False

        # t2 に無効化 (訂正) が起きると has_correction=True になる
        with repo._connect() as conn:
            conn.execute(
                "UPDATE event_item_versions SET invalidated_at = ? "
                "WHERE item_id = 'ev-1' AND version = 1",
                (t2.isoformat(),),
            )
        rows_after = repo.stale_event_rows(active_since=t0 - timedelta(days=1))
        assert rows_after[0].has_correction is True
