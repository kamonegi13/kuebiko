"""Step A1 (1F + 1D) 強化点の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.ops.finding_runner import run_monitors
from src.ops.findings import Monitor
from src.ops.monitors.pir_lifecycle import check_pir_lifecycle
from src.ops.monitors.queue import check_queue
from src.ops.monitors.recall_audit import GEO_REJECT_INFO_THRESHOLD, check_recall_audit
from src.ops.monitors.source_sn import check_source_sn
from src.ops.monitors.sources import check_sources
from src.ops.monitors.storage_growth import check_storage_growth
from src.storage.run_history import RunHistoryRepository
from src.storage.source_health_hygiene import (
    is_orphaned_health_row,
    purge_orphaned_source_fetch_health,
)
from src.ui.api import dashboard_layout as dl


class TestSilentMonitorExceptionsRemoved:
    def test_four_monitors_raise_and_trigger_monitor_failed(self, tmp_path: Path) -> None:
        """1F: 4 モニターが DB 例外を黙殺せず finding_runner で jobs.monitor_failed を発報する。"""
        repo = RunHistoryRepository(tmp_path / "broken.db")
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)

        class _BrokenRepo:
            def _connect(self) -> Any:
                raise RuntimeError("db unavailable")

        for fn in (check_recall_audit, check_pir_lifecycle, check_source_sn, check_storage_growth):
            with pytest.raises(RuntimeError, match="db unavailable"):
                fn(_BrokenRepo(), now)  # type: ignore[arg-type]

        # finding_runner が例外を捕捉し jobs.monitor_failed:<name> を記録すること
        def _boom(_repo: RunHistoryRepository, _now: datetime) -> list[Any]:
            raise RuntimeError("simulated sql failure")

        diff = run_monitors(repo, [Monitor("recall_audit", _boom)], now=now)
        assert diff.failed_monitors == ("recall_audit",)
        assert any(r.key == "jobs.monitor_failed:recall_audit" for r in diff.new)


class TestRecallAuditGeoCues:
    def test_counts_only_geo_cue_rejections(self, tmp_path: Path) -> None:
        repo = RunHistoryRepository(tmp_path / "geo.db")
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
        ts = (now - timedelta(hours=2)).isoformat()
        with repo._connect() as con:
            for i in range(GEO_REJECT_INFO_THRESHOLD):
                con.execute(
                    "INSERT INTO triage_rejections "
                    "(article_id, url, title, feed_title, feed_url, importance, reason, ts) "
                    "VALUES (?, ?, ?, 'F', 'https://ex/feed', 'low', 'triage', ?)",
                    (f"g-{i}", f"https://ex/g{i}", "PLA navy exercise near Taiwan Strait", ts),
                )
            for i in range(10):
                con.execute(
                    "INSERT INTO triage_rejections "
                    "(article_id, url, title, feed_title, feed_url, importance, reason, ts) "
                    "VALUES (?, ?, ?, 'F', 'https://ex/feed', 'low', 'triage', ?)",
                    (f"n-{i}", f"https://ex/n{i}", "Generic product pricing update", ts),
                )
        findings = check_recall_audit(repo, now)
        assert findings is not None
        geo_f = [f for f in findings if f.key == "recall.geo_cue_reject_queue"]
        assert len(geo_f) == 1
        assert geo_f[0].detail["geo_cue_rejections_7d"] == GEO_REJECT_INFO_THRESHOLD


class TestOpsNoticesExpirationAndAbandoned:
    def test_expire_stale_excludes_from_retry_and_emits_notify_abandoned(
        self, tmp_path: Path
    ) -> None:
        repo = RunHistoryRepository(tmp_path / "ops.db")
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
        old_dt = now - timedelta(days=35)
        recent_dt = now - timedelta(hours=30)

        repo.record_ops_notice(
            title="Old stuck notice",
            body="old",
            importance="high",
            sent=False,
            when=old_dt,
        )
        repo.record_ops_notice(
            title="Max attempts notice",
            body="fail5",
            importance="high",
            sent=False,
            when=recent_dt,
        )
        notices = repo.list_ops_notices()
        max_att_id = next(n["id"] for n in notices if n["title"] == "Max attempts notice")
        for _ in range(5):
            repo.mark_ops_notice_retry(max_att_id, sent=False)

        # 退避前: attempts >= 5 の行が notify.abandoned として発報される (無音にならない)
        pre_keys = {f.key for f in check_queue(repo, now)}
        assert "notify.abandoned" in pre_keys

        # 日次メンテナンスで退避 (expired_at 付与)
        expired = repo.expire_stale_ops_notices(now=now)
        assert expired == 2

        # 退避後は再送キュー・notify.unsent から外れ、直近 24h 分のみ abandoned で集約発報
        assert repo.list_unsent_ops_notices(since=now - timedelta(days=60)) == []
        post_keys = {f.key for f in check_queue(repo, now)}
        assert "notify.unsent" not in post_keys
        assert "notify.abandoned" in post_keys

        # 25 時間後には abandoned も収束する
        later_keys = {f.key for f in check_queue(repo, now + timedelta(hours=25))}
        assert "notify.abandoned" not in later_keys


class TestSourceFetchHealthOrphanHygiene:
    def test_orphan_detection_respects_grace_and_ratio_guard(self, tmp_path: Path) -> None:
        repo = RunHistoryRepository(tmp_path / "sh.db")
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
        old_ts = (now - timedelta(hours=72)).isoformat()
        fresh_ts = (now - timedelta(hours=6)).isoformat()

        # 6 本中 1 本だけ古い孤立行 (16.7% <= 20%) + 1 本は 6h 前の新しい未登録行 (保護)
        with repo._connect() as conn:
            for i in range(4):
                conn.execute(
                    "INSERT INTO source_fetch_health "
                    "(source_key, name, consecutive_failures, updated_at) VALUES (?, ?, 0, ?)",
                    (f"https://active{i}.example/feed", f"Active {i}", fresh_ts),
                )
            conn.execute(
                "INSERT INTO source_fetch_health "
                "(source_key, name, consecutive_failures, updated_at) VALUES (?, ?, 99, ?)",
                ("https://old-orphan.example/feed", "Old Orphan", old_ts),
            )
            conn.execute(
                "INSERT INTO source_fetch_health "
                "(source_key, name, consecutive_failures, updated_at) VALUES (?, ?, 1, ?)",
                ("https://new-unreg.example/feed", "New Unreg", fresh_ts),
            )

        active = frozenset(f"https://active{i}.example/feed" for i in range(4))
        # 空集合なら fail-safe で False / 0
        rows = repo.list_source_fetch_health()
        assert not any(is_orphaned_health_row(r, None, now) for r in rows)
        assert purge_orphaned_source_fetch_health(repo, now, active_keys=frozenset()) == 0

        # 削除割合上限 (10%) を超えると中止
        assert (
            purge_orphaned_source_fetch_health(repo, now, active_keys=active, max_delete_ratio=0.10)
            == 0
        )

        # 20% 以内なら古い孤立行のみ削除され、6h 前の行は残る
        deleted = purge_orphaned_source_fetch_health(repo, now, active_keys=active)
        assert deleted == 1
        remaining = {r.source_key for r in repo.list_source_fetch_health()}
        assert "https://old-orphan.example/feed" not in remaining
        assert "https://new-unreg.example/feed" in remaining

    def test_sources_monitor_uses_ts_column_and_skips_orphans(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.ops.monitors import sources as sources_mon

        repo = RunHistoryRepository(tmp_path / "src_mon.db")
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
        old_ts = (now - timedelta(hours=72)).isoformat()
        with repo._connect() as conn:
            conn.execute(
                "INSERT INTO source_fetch_health "
                "(source_key, name, consecutive_failures, updated_at) VALUES (?, ?, 50, ?)",
                ("https://orphan.example/feed", "Orphan Feed", old_ts),
            )
            conn.execute(
                "INSERT INTO triage_rejections "
                "(article_id, url, title, feed_title, feed_url, importance, reason, ts) "
                "VALUES ('a1', 'https://ex/1', 't', 'Good', 'https://good.example/feed', "
                "'low', 'triage', ?)",
                (now.isoformat(),),
            )
        monkeypatch.setattr(
            sources_mon,
            "active_configured_source_keys",
            lambda db_path=None: frozenset({"https://good.example/feed"}),
        )
        findings = check_sources(repo, now, host_block_path=tmp_path / "missing.json")
        assert not any("orphan" in f.title.lower() for f in findings)


class TestDashboard1DHardening:
    def test_default_widgets_include_morning_triage_contiguously(self) -> None:
        layout = dl.DashboardLayout.model_validate({"widgets": dl._DEFAULT_WIDGETS})
        ids = [w.id for w in layout.widgets]
        assert "morning_triage" in ids
        assert all(w.x + w.w <= dl.GRID_COLS for w in layout.widgets)

    def test_morning_triage_cache_key_isolates_auth_tier_and_public_safe(self) -> None:
        req_local = SimpleNamespace(
            state=SimpleNamespace(authenticated=False, auth_available=False)
        )
        req_t0 = SimpleNamespace(state=SimpleNamespace(authenticated=False, auth_available=True))
        req_t1 = SimpleNamespace(state=SimpleNamespace(authenticated=True, auth_available=True))

        k_local = dl._morning_triage_cache_key(req_local, hours=24, public_safe=False)  # type: ignore[arg-type]
        k_t0 = dl._morning_triage_cache_key(req_t0, hours=24, public_safe=True)  # type: ignore[arg-type]
        k_t1 = dl._morning_triage_cache_key(req_t1, hours=24, public_safe=False)  # type: ignore[arg-type]
        assert len({k_local, k_t0, k_t1}) == 3
