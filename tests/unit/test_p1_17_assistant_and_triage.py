"""Phase 1-17 (分析チャット 2 新ツール) & Phase 1-14b (Morning Triage) 単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.assistant.north_star_tools import CAUSALITY_DISCLAIMER
from src.assistant.tools import TOOL_HANDLERS, ToolContext, execute_tool
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.ui.services.morning_triage import build_morning_triage


@pytest.mark.asyncio
async def test_actor_graph_neighborhood_permanently_excludes_lineage(tmp_path: Path) -> None:
    db_path = tmp_path / "graph.db"
    repo = RunHistoryRepository(db_path)
    now = datetime.now(UTC)
    now_iso = now.isoformat()
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-g1",
            title="APT41 targets energy grid",
            url="https://example.com/g1",
            feed_title="Feed",
            importance="high",
            category="apt",
            status="posted",
            created_at=now,
        )
    )
    repo.add_article_entities("art-g1", [("actor", "apt41"), ("victim_org", "PowerCo")])
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_item_members ("
            "  item_id, article_id, joined_at, contributed_new_facts, join_signal"
            ") VALUES ('ev1', 'art-g1', ?, 1, 'seed')",
            (now_iso,),
        )
        for edge_type, key in (
            ("same_actor", "ev1|ev2|same_actor|v1"),
            ("incident", "ev1|ev3|incident|v1"),
            ("lineage", "ev1|ev4|lineage|v1"),
        ):
            conn.execute(
                "INSERT INTO event_edge_records ("
                "  derived_at, edge_key, item_a, item_b, root_a, root_b,"
                "  edge_type, score, created_at"
                ") VALUES ('2026-12-31', ?, 'ev1', 'ev2', 'ev1', 'ev2', ?, 0.9, ?)",
                (key, edge_type, now_iso),
            )

    ctx = ToolContext(repo=repo, embedder=None, db_path=db_path)
    assert "actor_graph_neighborhood" in TOOL_HANDLERS
    payload, _label = await execute_tool(
        "actor_graph_neighborhood", {"name": "APT41", "days": 90}, ctx
    )
    edge_types = {e["edge_type"] for e in payload["edges"]}
    assert "same_actor" in edge_types
    assert "incident" in edge_types
    assert "lineage" not in edge_types
    assert "PowerCo" in payload["related_victims"]


@pytest.mark.asyncio
async def test_theatre_cyber_timeline_validates_enum_and_attaches_baseline(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "th.db"
    repo = RunHistoryRepository(db_path)
    now = datetime.now(UTC)
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-tw-mil",
            title="PLA Navy conducts Taiwan Strait drill",
            url="https://example.com/tw-mil",
            feed_title="Defense News",
            importance="medium",
            category="geopolitical",
            status="posted",
            pmesii_m=True,
            published_at=now,
            created_at=now,
        )
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-tw-cyb",
            title="APT targets Taiwan semiconductor supplier",
            url="https://example.com/tw-cyb",
            feed_title="BleepingComputer",
            importance="high",
            category="apt",
            status="posted",
            victim_country_iso="TW",
            published_at=now,
            created_at=now,
        )
    )

    ctx = ToolContext(repo=repo, embedder=None, db_path=db_path)
    bad, _ = await execute_tool("theatre_cyber_timeline", {"theatre": "mars_orbit"}, ctx)
    assert "error" in bad

    ok, _ = await execute_tool(
        "theatre_cyber_timeline", {"theatre": "taiwan_strait", "days": 14}, ctx
    )
    assert len(ok["military_geopolitical_events"]) == 1
    assert len(ok["cyber_events"]) == 1
    assert ok["baseline_coverage_days"] >= 1
    assert ok["baseline_90d_weekly_avg"] > 0
    assert ok["note"] == CAUSALITY_DISCLAIMER


def test_build_morning_triage_separates_lanes_and_applies_caps(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "mt.db")
    now = datetime.now(UTC)
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-jp",
            title="Japanese utility reports confirmed disruption",
            url="https://example.com/jp",
            feed_title="ITmedia",
            importance="high",
            category="breach",
            status="posted",
            posted_channel="alert",
            victim_country_iso="JP",
            published_at=now,
            created_at=now,
        )
    )
    res = build_morning_triage(repo, hours=24, now=now)
    assert res["today_must_read"]["A1"]["total"] == 1
    assert res["today_must_read"]["A1"]["items"][0]["article_id"] == "art-jp"
    assert len(res["theatre_watch"]) == 9
