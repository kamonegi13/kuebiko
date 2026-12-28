"""実効重要度ティア (src/cti/importance_tier.py) と更新処理の単体テスト (M9b / AN-05)。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.cti.importance_tier import effective_tier, tier_consumer_enabled
from src.cti.importance_v2 import ImportanceV2
from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository
from src.ui.services.importance_v2_job import record_importance_v2

_RANK = {"low": 0, "medium": 1, "high": 2}

_LEVEL_CASES: list[tuple[str | None, bool, str | None]] = [
    ("S3", True, "high"),  # level 1 -> high
    ("S3", False, "medium"),  # level 2 -> medium
    ("S2", True, "medium"),  # level 3 -> medium
    ("S2", False, "low"),  # level 4 -> low
    ("S1", True, "low"),  # level 5 -> low
    ("S1", False, "low"),  # level 6 -> low
    (None, False, None),  # no severity -> unchanged
]


@pytest.mark.parametrize("triage", ["high", "medium", "low"])
@pytest.mark.parametrize(("severity", "relevant", "expected_floor"), _LEVEL_CASES)
def test_never_lowers_triage(
    triage: str,
    severity: str | None,
    relevant: bool,
    expected_floor: str | None,
) -> None:
    """triage 3 値 × level 7 通りで一度も triage を下げないこと (AN-05)。"""
    got = effective_tier(triage, severity, relevant)
    assert got in _RANK
    assert _RANK[got] >= _RANK[triage]
    if expected_floor is not None:
        assert _RANK[got] >= _RANK[expected_floor]


def test_empty_triage_and_no_severity_returns_empty() -> None:
    assert effective_tier("", None, False) == ""
    assert effective_tier("", "", True) == ""
    assert effective_tier("", "S3", True) == "high"
    assert effective_tier("medium", "S3", True) == "high"
    assert effective_tier("medium", "S2", False) == "medium"


def test_tier_consumer_enabled_parses_comma_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IMPORTANCE_TIER_CONSUMERS", "none")
    assert tier_consumer_enabled("digest") is False

    monkeypatch.setenv("IMPORTANCE_TIER_CONSUMERS", "digest, focus , map")
    assert tier_consumer_enabled("digest") is True
    assert tier_consumer_enabled("focus") is True
    assert tier_consumer_enabled("map") is True
    assert tier_consumer_enabled("public") is False


def test_update_importance_tiers_persists_article_tier_and_event_best_level(tmp_path: Path) -> None:
    """V2 保存後の update_importance_tiers が importance_tier と best_level を埋める。"""
    repo = RunHistoryRepository(db_path=tmp_path / "tiers.db")
    now = datetime.now(UTC)
    run_id = repo.start_run(RunRecord(started_at=now, pipeline="rss", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-1",
            title="S3 relevant medium",
            url="https://example.test/1",
            status="posted",
            importance="medium",
            created_at=now,
        )
    )
    repo.save_importance_v2(
        "art-1",
        ImportanceV2(
            severity="S3",
            severity_basis="exploited",
            strategic_weight=None,
            jp="targeted",
            nations=("JP",),
            sir_ids=(),
            relevant=True,
            rule_version="v1",
        ),
    )
    iso = now.isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_items (id, importance, status, origin,"
            " first_reported_at, last_reported_at, created_at, updated_at)"
            " VALUES ('ev-1', 'medium', 'active', 'live', ?, ?, ?, ?)",
            (iso, iso, iso, iso),
        )
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at, join_signal)"
            " VALUES ('ev-1', 'art-1', ?, 'seed')",
            (iso,),
        )

    art_n, ev_n = repo.update_importance_tiers(["art-1"])
    assert (art_n, ev_n) == (1, 1)

    with repo._connect() as conn:  # noqa: SLF001
        tier = conn.execute(
            "SELECT importance_tier FROM articles WHERE article_id='art-1'"
        ).fetchone()["importance_tier"]
        best = conn.execute("SELECT best_level FROM event_items WHERE id='ev-1'").fetchone()[
            "best_level"
        ]
    assert tier == "high"
    assert best == 1


def test_record_importance_v2_calls_update_importance_tiers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    class _FakeRepo:
        def pending_importance_inputs(self, **kwargs: object) -> dict[str, object]:
            return {"a1": object()}

        def save_importance_v2(self, aid: str, rec: object) -> None:
            pass

        def update_importance_tiers(self, aids: list[str]) -> tuple[int, int]:
            calls.append(list(aids))
            return (len(aids), 0)

    monkeypatch.setenv("IMPORTANCE_V2_RECORD", "1")
    monkeypatch.setattr("src.ui.services.importance_v2_job.derive", lambda _inp: object())

    res = record_importance_v2(_FakeRepo())
    assert res["recorded"] == 1
    assert calls == [["a1"]]


def test_search_consumer_list_articles_and_facet_ok(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.search.models import SearchFacets
    from src.search.retriever import _facet_ok

    repo = RunHistoryRepository(tmp_path / "search.db")
    run_id = repo.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="rss", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="s1",
            title="Level 1 promoted",
            url="https://example.test/s1",
            importance="medium",
            status="posted",
            posted_channel="alert",
        )
    )
    repo.save_importance_v2(
        "s1",
        ImportanceV2(
            severity="S3",
            severity_basis="exploited",
            strategic_weight=None,
            jp="targeted",
            nations=("JP",),
            sir_ids=(),
            relevant=True,
            rule_version="v1",
        ),
    )
    repo.update_importance_tiers(["s1"])

    monkeypatch.setenv("IMPORTANCE_TIER_CONSUMERS", "none")
    assert [a.article_id for a in repo.list_articles(importance="high")] == []
    rec = repo.list_articles(importance="medium")[0]
    assert rec.importance_tier == "high"
    assert not _facet_ok(rec, SearchFacets(importance="high"), None)

    monkeypatch.setenv("IMPORTANCE_TIER_CONSUMERS", "search")
    assert [a.article_id for a in repo.list_articles(importance="high")] == ["s1"]
    assert _facet_ok(rec, SearchFacets(importance="high"), None)
    assert _facet_ok(rec, SearchFacets(importance_in=("medium", "high")), None)


def test_map_consumer_clause_and_overview_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import timedelta

    from src.ui.services.geo_cyber_map import _importance_clause
    from src.ui.services.overview import _actionable_count, _japan_targeted_count

    monkeypatch.setenv("IMPORTANCE_TIER_CONSUMERS", "none")
    assert _importance_clause("high") == " AND importance = 'high'"
    assert _importance_clause("high", "a.importance") == " AND a.importance = 'high'"

    monkeypatch.setenv("IMPORTANCE_TIER_CONSUMERS", "map")
    assert _importance_clause("high") == " AND COALESCE(importance_tier, importance) = 'high'"
    assert (
        _importance_clause("medium_up", "a.importance")
        == " AND COALESCE(a.importance_tier, a.importance) IN ('high', 'medium')"
    )

    repo = RunHistoryRepository(tmp_path / "map.db")
    now = datetime.now(UTC)
    run_id = repo.start_run(RunRecord(started_at=now, pipeline="rss", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="m1",
            title="JP S3 medium",
            url="https://example.test/m1",
            importance="medium",
            status="posted",
            posted_channel="japan_watch",
            victim_country_iso="JP",
            created_at=now,
        )
    )
    repo.save_importance_v2(
        "m1",
        ImportanceV2(
            severity="S3",
            severity_basis="exploited",
            strategic_weight=None,
            jp="targeted",
            nations=("JP",),
            sir_ids=(),
            relevant=True,
            rule_version="v1",
        ),
    )
    repo.update_importance_tiers(["m1"])

    since = now - timedelta(days=1)
    until = now + timedelta(days=1)
    with repo._connect() as con:  # noqa: SLF001
        monkeypatch.setenv("IMPORTANCE_TIER_CONSUMERS", "none")
        assert _japan_targeted_count(con, since, until) == 1
        assert _actionable_count(con, since, until) == 0

        monkeypatch.setenv("IMPORTANCE_TIER_CONSUMERS", "map")
        assert _japan_targeted_count(con, since, until) == 1
        assert _actionable_count(con, since, until) == 1
