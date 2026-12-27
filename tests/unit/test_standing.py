"""AN-07: 常設の問い収穫における CI 分野 (critical_infra 含む) の照合テスト。"""

from __future__ import annotations

from src.assessment.standing import _match_rules


def test_critical_infra_victim_matches_r2() -> None:
    """victim_sector='critical_infra' が国家系アクターの隣接動機 (R2) で収穫される。"""
    row = {
        "article_id": "art-ci-1",
        "intent": "disruption",
        "victim_country": "US",
        "victim_sector": "critical_infra",
    }
    rule = _match_rules(
        row,
        entity_keys={"actor:volt_typhoon"},
        nation="cn",
        nation_by_key={"volt_typhoon": "cn"},
        actor_only=True,
    )
    assert rule == "R2"


def test_update_standing_ci_sectors_rewrites_only_sector_leaves() -> None:
    """victim_sector in 葉のみ CI_VICTIM_SECTORS へ置換し、他の腕・slots を変えない。"""
    from scripts.update_standing_ci_sectors import update_questions
    from src.cti.vocab_sets import CI_VICTIM_SECTORS

    questions = [
        {
            "situation_id": "s-standing-q-abc",
            "frame_id": "trend",
            "slots": {"target_country": "JP", "target_scope": "all_ci"},
            "evidence_condition": {
                "any": [
                    {"property": "victim_country", "op": "eq", "value": "JP"},
                    {
                        "all": [
                            {"property": "actor_nation", "op": "in", "value": ["cn"]},
                            {
                                "property": "victim_sector",
                                "op": "in",
                                "value": ["defense", "energy", "transportation"],
                            },
                        ]
                    },
                ]
            },
        },
        {
            "situation_id": "s-standing-q-other",
            "frame_id": "trend",
            "slots": {"target_country": "JP", "target_scope": "all_orgs"},
            "evidence_condition": {"property": "victim_country", "op": "eq", "value": "JP"},
        },
    ]
    updated, diffs = update_questions(questions)
    assert len(diffs) == 1
    assert diffs[0]["situation_id"] == "s-standing-q-abc"
    leaf = updated[0]["evidence_condition"]["any"][1]["all"][1]
    assert leaf["value"] == list(CI_VICTIM_SECTORS)
    assert "critical_infra" in leaf["value"]
    assert "transportation" not in leaf["value"]
    assert updated[0]["slots"] == questions[0]["slots"]
    assert updated[1] == questions[1]


def test_harvest_standing_evidence_sector_filter_and_dry_run(tmp_path: object) -> None:
    """sector='critical_infra' + dry_run=True で書き込まずに件数だけを返す。"""
    from datetime import UTC, datetime
    from pathlib import Path

    from src.assessment.situation_store import SituationStore
    from src.assessment.standing import ensure_standing_situations, harvest_standing_evidence
    from src.storage.records import ArticleRecord, RunRecord
    from src.storage.run_history import RunHistoryRepository

    assert isinstance(tmp_path, Path)
    db = tmp_path / "standing_ci.db"
    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    repo = RunHistoryRepository(db_path=db)
    store = SituationStore(db_path=db)
    ensure_standing_situations(store=store, now_iso=now.isoformat())

    run_id = repo.start_run(RunRecord(started_at=now, pipeline="rss", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-ci-only",
            title="Volt Typhoon targets CI",
            url="https://kuebiko.example/ci",
            status="posted",
            importance="high",
            category="apt",
            socio_political_intent="disruption",
            victim_sector_canonical="critical_infra",
            created_at=now,
        )
    )
    with repo._connect() as conn:
        conn.execute(
            "INSERT INTO article_entities (article_id, entity_type, value, created_at)"
            " VALUES (?, ?, ?, ?)",
            ("art-ci-only", "actor", "volt_typhoon", now.isoformat()),
        )

    dry_count = harvest_standing_evidence(
        store=store,
        repo=repo,
        db_path=db,
        now_iso=now.isoformat(),
        lookback_hours=720,
        cap=200,
        sector="critical_infra",
        dry_run=True,
    )
    assert dry_count == 1
    assert store.evidence_article_ids("s-standing-prepos-cn") == []

    applied = harvest_standing_evidence(
        store=store,
        repo=repo,
        db_path=db,
        now_iso=now.isoformat(),
        lookback_hours=720,
        cap=200,
        sector="critical_infra",
        dry_run=False,
    )
    assert applied == 1
    assert store.evidence_article_ids("s-standing-prepos-cn") == ["art-ci-only"]
