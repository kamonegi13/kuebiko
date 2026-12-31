"""Phase 1-06b: KEV 単独事象化 & PIR 7 日再評価トリガ単体テスト。"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from src.cti.kev_standalone import (
    ORIGIN_KEV_STANDALONE,
    create_standalone_kev_events,
    kev_standalone_item_id,
)
from src.pir.models import Pir, StrongSignals
from src.pir.reeval_trigger import refresh_pir_entities_window
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord


def test_kev_standalone_creates_idempotent_event_with_registration_anchor(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "kev.db")
    now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
    added = date(2026, 12, 29)

    res1 = create_standalone_kev_events(repo, [("CVE-2026-99999", added)], now=now)
    assert res1.created == 1
    assert res1.skipped_existing == 0
    assert res1.created_ids == (kev_standalone_item_id("CVE-2026-99999"),)

    with repo._connect() as conn:  # noqa: SLF001
        row = conn.execute(
            "SELECT id, origin, importance, first_reported_at FROM event_items WHERE id = ?",
            (kev_standalone_item_id("CVE-2026-99999"),),
        ).fetchone()
    assert row is not None
    assert row["origin"] == ORIGIN_KEV_STANDALONE
    assert row["importance"] == "high"
    assert str(row["first_reported_at"]).startswith("2026-12-29")

    # 冪等性: 2 回目は作成しない
    res2 = create_standalone_kev_events(repo, [("CVE-2026-99999", added)], now=now)
    assert res2.created == 0
    assert res2.skipped_existing == 1


def test_kev_standalone_skips_when_article_event_already_exists(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "kev2.db")
    now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
    now_iso = now.isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_items ("
            "  id, origin, status, change_kind, current_version, importance,"
            "  best_source_tier, independent_sources, state_media_count,"
            "  unclassified_sources, first_reported_at, last_reported_at,"
            "  created_at, updated_at"
            ") VALUES ("
            "  'ev-existing', 'live', 'active', 'new', 1, 'high', 'major', 1, 0, 0, ?, ?, ?, ?"
            ")",
            (now_iso, now_iso, now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO event_item_members ("
            "  item_id, article_id, joined_at, contributed_new_facts, join_signal"
            ") VALUES ('ev-existing', 'art-cve', ?, 1, 'seed')",
            (now_iso,),
        )
        conn.execute(
            "INSERT INTO article_entities (article_id, entity_type, value, created_at) "
            "VALUES ('art-cve', 'cve', 'CVE-2026-88888', ?)",
            (now_iso,),
        )

    res = create_standalone_kev_events(repo, [("CVE-2026-88888", date(2026, 12, 30))], now=now)
    assert res.created == 0
    assert res.skipped_existing == 1


def test_pir_window_reeval_refreshes_entities_and_removes_on_disable(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "pir.db")
    now = datetime.now(UTC)
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-match",
            title="Zero-day exploit in AcmeGateway VPN",
            url="https://example.com/1",
            feed_title="Feed",
            importance="high",
            category="vuln",
            status="posted",
            posted_channel="alert",
            summary="Active exploitation of AcmeGateway VPN appliances.",
            created_at=now,
        )
    )
    pir = Pir(
        id="pir_test_acme",
        title="AcmeGateway",
        description="Monitor AcmeGateway exploits",
        enabled=True,
        strong_signals=StrongSignals(keywords=["AcmeGateway"]),
    )
    res1 = refresh_pir_entities_window(repo, pir, pir_id=pir.id, lookback_days=7, now=now)
    assert res1.added_entities == 1

    # 無効化時は窓内の既存 pir エンティティを削除
    disabled = pir.model_copy(update={"enabled": False})
    res2 = refresh_pir_entities_window(repo, disabled, pir_id=pir.id, lookback_days=7, now=now)
    assert res2.removed_entities == 1
    assert res2.added_entities == 0
