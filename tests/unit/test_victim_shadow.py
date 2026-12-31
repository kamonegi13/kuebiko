"""P4-02a: article_victims C1〜C7 shadow 投影・比較テスト。"""

from __future__ import annotations

from pathlib import Path

from src.cti.victim_shadow import (
    LegacyC1ToC7Snapshot,
    compare_c1_c7_shadow,
    evaluate_article_victims_shadow,
    parse_count_expr,
    project_c1_c7,
)
from src.storage.article_victims_store import ArticleVictimRow, upsert_article_victims
from src.storage.run_history import RunHistoryRepository


def _row(
    name: str,
    *,
    role: str = "subject",
    impact: str = "data_exposure",
    confirmation: str = "confirmed",
    country_resolved: str | None = "JP",
    sector_resolved: str | None = "energy",
    is_critical_infra: bool = False,
    count_expr: str | None = None,
    access_confirmed: bool = False,
) -> ArticleVictimRow:
    return ArticleVictimRow(
        article_id="art-1",
        row_idx=0,
        name=name,
        role=role,
        impact=impact,
        confirmation=confirmation,
        country_resolved=country_resolved,
        sector_resolved=sector_resolved,
        is_critical_infra=is_critical_infra,
        count_expr=count_expr,
        access_confirmed=access_confirmed,
    )


def test_parse_count_expr_handles_japanese_and_english_units() -> None:
    assert parse_count_expr("約12万人") == 120_000
    assert parse_count_expr("50,000 accounts") == 50_000
    assert parse_count_expr("2.5 million users") == 2_500_000
    assert parse_count_expr(None) == 0


def test_project_c1_c7_only_uses_subject_rows() -> None:
    rows = [
        _row(
            "TokyoGrid",
            role="subject",
            confirmation="confirmed",
            country_resolved="JP",
            sector_resolved="energy",
            is_critical_infra=True,
            count_expr="約3万人",
        ),
        _row(
            "VendorCloud",
            role="supplier",
            confirmation="confirmed",
            country_resolved="US",
            sector_resolved="it",
            count_expr="100万人",
        ),
    ]
    proj = project_c1_c7(rows)
    assert proj.c1_jp_urgent_eligible is True
    assert proj.c2_v2_alert_subject_confirmed is True
    assert proj.c4_japan_subject is True
    assert proj.c5_stated_victim_count == 30_000  # supplier の 100万人は含めない
    assert proj.c6_victim_countries == ("JP",)
    assert proj.c7_victim_sectors == ("energy",)
    assert proj.c7_jp_ci_hit is True
    assert proj.e1_non_subject_only is False


def test_e1_supplier_only_suppresses_legacy_jp_urgent_alert() -> None:
    rows = [
        _row("SubVendor", role="supplier", confirmation="confirmed", country_resolved="JP"),
    ]
    legacy = LegacyC1ToC7Snapshot(
        c1_jp_urgent_eligible=True,
        c2_v2_alert_subject_confirmed=True,
        c4_japan_subject=True,
        c6_victim_country="JP",
    )
    rep = compare_c1_c7_shadow("art-e1", rows, legacy, emit_log=False)
    assert rep.projection.e1_non_subject_only is True
    assert rep.projection.c1_jp_urgent_eligible is False
    assert rep.e1_suppressed_legacy_alert is True
    assert "c1_jp_urgent" in rep.diffs


def test_evaluate_article_victims_shadow_reads_db(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "v.db")
    upsert_article_victims(
        repo,
        "art-db",
        [
            _row(
                "AlphaJP",
                role="subject",
                confirmation="confirmed",
                country_resolved="JP",
                sector_resolved="finance",
                is_critical_infra=True,
                count_expr="15,000件",
            )
        ],
    )
    legacy = LegacyC1ToC7Snapshot(
        c1_jp_urgent_eligible=True,
        c2_v2_alert_subject_confirmed=True,
        c4_japan_subject=True,
        c5_stated_victim_count=15_000,
        c6_victim_country="JP",
        c7_victim_sector="finance",
        c7_jp_ci_hit=True,
    )
    rep = evaluate_article_victims_shadow(repo, "art-db", legacy, emit_log=False)
    assert rep.matched is True
    assert rep.diffs == ()
