"""Phase 1-13 / 1-14a: レーン A1〜A4/B 判定器 & 10 戦域分類器単体テスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from scripts.backfill_theatre_90d import run_backfill
from src.cti.lane_classifier import (
    LaneArticleInput,
    apply_daily_lane_cap,
    classify_article_lanes,
    classify_theatre,
)
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord


def test_theatre_word_boundary_prevents_pla_plant_and_nato_senator_false_positives() -> None:
    assert classify_theatre("Zaporizhzhia nuclear plant ceasefire talks") == "none"
    assert classify_theatre("US senator comments on platform security") == "none"
    assert classify_theatre("PLA Navy conducts Taiwan Strait exercise") == "taiwan_strait"
    assert classify_theatre("NATO Baltic Sea submarine cable protection") == "baltic_europe"


def test_classify_lanes_independent_promotion_and_eager_translate() -> None:
    # A1 (JP harm) + A2 (KEV) -> eager_translate=True, rank=1
    res_jp = classify_article_lanes(
        LaneArticleInput(
            title="Japanese bank hit by CVE-2026-0001",
            victim_country_iso="JP",
            cves=frozenset({"CVE-2026-0001"}),
            importance="high",
            posted_channel="alert",
        ),
        kev_cves=frozenset({"CVE-2026-0001"}),
    )
    assert "A1" in res_jp.lanes
    assert "A2" in res_jp.lanes
    assert res_jp.theatre == "east_china_sea"
    assert res_jp.priority_rank == 1
    assert res_jp.eager_translate is True

    # Low-importance medium-only PIR catch-all -> eager_translate=False
    res_low = classify_article_lanes(
        LaneArticleInput(
            title="Minor PoC published for niche library",
            importance="low",
            pir_ids=("pir_new_poc_vuln",),
        ),
        high_pir_ids=frozenset({"pir_china_apt"}),
    )
    assert res_low.lanes == ("B",)
    assert res_low.eager_translate is False


def test_daily_lane_cap_reports_overflow() -> None:
    items = [f"item-{i}" for i in range(14)]
    sl = apply_daily_lane_cap("A3", items)
    assert sl.cap == 10
    assert len(sl.visible) == 10
    assert sl.overflow_count == 4
    assert sl.total_count == 14


def test_backfill_theatre_90d_populates_columns_deterministically(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "bf.db")
    now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="a-tw",
            title="PLA Air Force enters Taiwan ADIZ near Kinmen",
            url="https://example.com/tw",
            feed_title="Defense News",
            importance="high",
            category="geopolitical",
            status="posted",
            posted_channel="watch",
            created_at=now,
        )
    )
    res = run_backfill(repo, days=90, apply=True, now=now)
    assert res["processed"] == 1
    assert res["theatre_counts"]["taiwan_strait"] == 1

    with repo._connect() as conn:  # noqa: SLF001
        row = conn.execute(
            "SELECT theatre, lanes_json FROM articles WHERE article_id='a-tw'"
        ).fetchone()
    assert row["theatre"] == "taiwan_strait"
    parsed = json.loads(row["lanes_json"])
    assert "A3" in parsed["lanes"]
