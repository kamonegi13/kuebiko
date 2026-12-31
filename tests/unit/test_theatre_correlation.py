"""P4-07: 戦域別 ±14 日並列相関サービス (theatre_correlation.py) 単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.storage.run_history import RunHistoryRepository
from src.ui.services.theatre_correlation import NON_CAUSALITY_DISCLAIMER, build_theatre_correlation


def test_theatre_correlation_uses_event_ts_anchor_and_reports_coverage_days(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "tc.db")
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    recent_pub = (now - timedelta(days=2)).isoformat()
    old_pub = (now - timedelta(days=40)).isoformat()
    created_now = now.isoformat()

    with repo._connect() as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        # 1. 東アジア地政学 (公開 2 日前 -> 14d 窓内)
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, status, category, "
            "victim_country_iso, published_at, created_at) "
            "VALUES (1, 'a1', 'https://ex/1', 't1', 'posted', 'geopolitical', 'TW', ?, ?)",
            (recent_pub, created_now),
        )
        # 2. 東アジアサイバー (公開 2 日前 -> 14d 窓内)
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, status, category, "
            "victim_country_iso, published_at, created_at) "
            "VALUES (1, 'a2', 'https://ex/2', 't2', 'posted', 'breach', 'JP', ?, ?)",
            (recent_pub, created_now),
        )
        # 3. 公開 40 日前だが created_at は今日 (バックフィル) -> EVENT_TS_EXPR なら 14d 窓外!
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, status, category, "
            "victim_country_iso, published_at, created_at) "
            "VALUES (1, 'a3', 'https://ex/3', 't3', 'posted', 'breach', 'JP', ?, ?)",
            (old_pub, created_now),
        )

    res = build_theatre_correlation(window_days=14, baseline_days=90, now=now, repo=repo)
    assert res["time_anchor"] == "EVENT_TS_EXPR"
    assert res["disclaimer"] == NON_CAUSALITY_DISCLAIMER
    assert res["coverage_days"] == 2  # recent_pub の日 + old_pub の日
    assert len(res["buckets"]) == 14

    ea = next(t for t in res["theatres"] if t["id"] == "east_asia")
    assert ea["military_geo_count"] == 1
    assert ea["cyber_count"] == 1  # a3 (40 日前) は 14d 窓に入らない!
    assert sum(ea["cyber_daily"]) == 1
    assert ea["cyber_weekly_baseline"] > 0
