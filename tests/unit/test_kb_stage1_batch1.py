"""Stage 1b 消費者 #1/#2/#3 配線・由来記録・H-G 前値隔離・M-i 境界 DI テスト (KB-2-02)。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from src.assessment.claim_guard import claim_mentions_subject
from src.assessment.revision_grounding import has_japan_link
from src.cti.ci_operator_roster import OperatorDef
from src.cti.japan_evidence import has_japan_org_or_city_evidence
from src.cti.victim_country_fill import infer_victim_country
from src.kb.provenance import get_prev_values, record_provenance, revert_consumer_rows
from src.kb.resolver import KnowledgeResolver
from src.kb.stage1_consumers import fill_victim_sector_with_kb
from src.kb.store import KBStore
from src.storage.kb_schema import ensure_kb_schema


def _build_resolver(tmp_path: Path) -> KnowledgeResolver:
    con = sqlite3.connect(":memory:")
    ensure_kb_schema(con, dialect="sqlite")
    ts = "2026-12-30T00:00:00+00:00"
    con.execute(
        "INSERT INTO kb_entities VALUES "
        "('wd:Q333894','wd:Q333894','organization','東京電力','東京電力','TEPCO','JP',"
        "'energy',NULL,35.67,139.75,0,'wikidata',40,'Q333894',?)",
        (ts,),
    )
    con.execute(
        "INSERT INTO kb_aliases VALUES ('東京電力','wd:Q333894','東京電力','label_ja','ja',40)"
    )
    con.execute("INSERT INTO kb_aliases VALUES ('tepco','wd:Q333894','TEPCO','label_en','en',40)")
    con.execute(
        "INSERT INTO kb_entities VALUES "
        "('wd:Q11463','wd:Q11463','organization','Adobe','アドビ','Adobe','US',"
        "'technology',NULL,37.33,-121.89,0,'wikidata',40,'Q11463',?)",
        (ts,),
    )
    con.execute("INSERT INTO kb_aliases VALUES ('adobe','wd:Q11463','Adobe','label_en','en',40)")
    con.execute(
        "INSERT INTO kb_meta VALUES ('wikidata','20261230','org_match_key:v1',2,'{}',?,'CC0','t')",
        (ts,),
    )
    con.commit()

    ov = tmp_path / "kb_overrides.yaml"
    ov.write_text(
        "entities:\n"
        "  - id: priv_corp\n"
        "    canonical_name: 秘密顧客X\n"
        "    country_iso: JP\n"
        "    sector_canonical: financial\n",
        encoding="utf-8",
    )
    ops = (OperatorDef(id="tepco", canonical="東京電力", aliases=("TEPCO",), sector="electricity"),)
    store = KBStore(
        shared_con=con,
        dialect="sqlite",
        allow_local_overrides=True,
        local_overrides_path=ov,
        operators_loader=lambda: ops,
    )
    return KnowledgeResolver(store)


def test_consumer1_victim_country_fill_flag_off_shadow_on_and_local_excluded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """消費者 #1: 既定 0 でバイト不変、shadow で書込なし、1 で補完、local_override は完全除外。"""
    kb = _build_resolver(tmp_path)

    # 既定 0 → None (現行と同一)
    monkeypatch.setenv("KB_VICTIM_COUNTRY_FILL", "0")
    assert (
        infer_victim_country(
            article_type="breaking",
            category="breach",
            victim_orgs=["Adobe"],
            title="Adobe reports breach",
            summary="Customer data exposed",
            kb=kb,
        )
        is None
    )

    # shadow → None (書込なし)
    monkeypatch.setenv("KB_VICTIM_COUNTRY_FILL", "shadow")
    assert (
        infer_victim_country(
            article_type="breaking",
            category="breach",
            victim_orgs=["Adobe"],
            title="Adobe reports breach",
            summary="Customer data exposed",
            kb=kb,
        )
        is None
    )

    # 1 → US 補完 + value_source 付き
    monkeypatch.setenv("KB_VICTIM_COUNTRY_FILL", "1")
    fill = infer_victim_country(
        article_type="breaking",
        category="breach",
        victim_orgs=["Adobe"],
        title="Adobe reports breach",
        summary="Customer data exposed",
        kb=kb,
    )
    assert fill is not None and fill.iso == "US" and fill.value_source is not None

    # M-a: local_override 由来組織は articles 補完に一切使わない
    assert (
        infer_victim_country(
            article_type="breaking",
            category="breach",
            victim_orgs=["秘密顧客X"],
            title="Incident at 秘密顧客X",
            summary="Details",
            kb=kb,
        )
        is None
    )


def test_consumer2_victim_sector_fill_and_local_excluded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """消費者 #2: 空/uncategorized 時のみ補完、既存業種は上書きせず、local_override は除外。"""
    kb = _build_resolver(tmp_path)
    monkeypatch.setenv("KB_VICTIM_SECTOR_FILL", "0")
    sec, raw, prov = fill_victim_sector_with_kb(
        None, None, article_type="breaking", category="breach", victim_orgs=["Adobe"], kb=kb
    )
    assert sec is None and raw is None and prov is None

    monkeypatch.setenv("KB_VICTIM_SECTOR_FILL", "1")
    sec, raw, prov = fill_victim_sector_with_kb(
        "uncategorized",
        "other",
        article_type="breaking",
        category="breach",
        victim_orgs=["Adobe"],
        kb=kb,
    )
    assert sec == "technology" and prov is not None and prov["prev_value"] == "uncategorized"

    # local_override は補完禁止
    sec2, _, prov2 = fill_victim_sector_with_kb(
        None, None, article_type="breaking", category="breach", victim_orgs=["秘密顧客X"], kb=kb
    )
    assert sec2 is None and prov2 is None


def test_consumer3_japan_evidence_and_boundary_di(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """消費者 #3 + M-i 境界 DI: KB_JAPAN_EVIDENCE=1 で英語組織名・非漢字組織も JP 認識。"""
    kb = _build_resolver(tmp_path)
    monkeypatch.setenv("KB_JAPAN_EVIDENCE", "1")
    assert has_japan_org_or_city_evidence(orgs=["TEPCO"], kb=kb) is True
    assert has_japan_org_or_city_evidence(orgs=["Adobe"], kb=kb) is False

    # M-i: revision_grounding / claim_guard が旗 ON 時に get_default_resolver() を非 None 注入する
    with patch("src.kb.resolver.get_default_resolver", return_value=kb) as mock_get:
        assert (
            has_japan_link(
                claim="Impact on power grid",
                anchors=["victim_org:TEPCO"],
                entity_keys=[],
                evidence_text="Cyber incident at TEPCO.",
            )
            is True
        )
        assert mock_get.called

    with patch("src.kb.resolver.get_default_resolver", return_value=kb) as mock_get2:
        assert claim_mentions_subject("TEPCO", frozenset({"JP"})) is True
        assert mock_get2.called


def test_provenance_isolation_and_optimistic_lock_revert() -> None:
    """H-E / H-G: S/N 前値隔離と楽観ロック巻戻しが連動して動作する。"""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute(
        "CREATE TABLE articles (article_id TEXT PRIMARY KEY, url TEXT, title TEXT, "
        "status TEXT, victim_country_iso TEXT, victim_sector_canonical TEXT)"
    )
    ensure_kb_schema(con, dialect="sqlite")
    con.execute(
        "INSERT INTO articles (article_id, url, title, status, victim_country_iso) "
        "VALUES ('a1', 'https://ex.test/1', 't', 'posted', 'JP')"
    )
    record_provenance(
        con,
        article_id="a1",
        consumer="victim_country",
        field="victim_country_iso",
        prev_value=None,
        new_value="JP",
        value_source="kb_wikidata",
        kb_rule="kb_org_high",
        snapshot_id="kb-snap-1",
        applied_at="2026-12-30T00:00:00+00:00",
    )
    con.commit()

    # H-G: 前値読出は None を返す
    prev = get_prev_values(con, ["a1"], "victim_country_iso")
    assert prev == {"a1": None}

    # H-E: 楽観ロックで復元される
    rep = revert_consumer_rows(
        con, consumer="victim_country", since_iso="2026-12-29T00:00:00+00:00", apply=True
    )
    assert rep.reverted == 1 and rep.skipped_modified == 0
    row = con.execute("SELECT victim_country_iso FROM articles WHERE article_id = 'a1'").fetchone()
    assert row["victim_country_iso"] is None
    assert get_prev_values(con, ["a1"], "victim_country_iso") == {}


def test_briefing_boundary_di_passes_non_none_kb_when_flag_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M-i: briefing._fill_victim_country は KB_VICTIM_COUNTRY_FILL=1 時に非 None の kb を渡す。"""
    from src.pipeline.briefing import _fill_victim_country
    from src.pipeline.summary import SummaryOutput

    kb = _build_resolver(tmp_path)
    monkeypatch.setenv("KB_VICTIM_COUNTRY_FILL", "1")
    summary = SummaryOutput(
        title_ja="Adobe 侵害",
        summary="Adobe data breach",
        category="breach",
        importance="medium",
        article_type="breaking",
        victim_orgs=["Adobe"],
    )
    captured: dict[str, Any] = {}
    orig_infer = infer_victim_country

    def _spy(**kwargs: Any) -> Any:
        captured["kb"] = kwargs.get("kb")
        return orig_infer(**kwargs)

    with (
        patch("src.kb.resolver.get_default_resolver", return_value=kb),
        patch("src.cti.victim_country_fill.infer_victim_country", side_effect=_spy),
    ):
        iso, raw, prov = _fill_victim_country(
            summary, "Adobe breach", None, None, article_id="art-1"
        )
    assert captured.get("kb") is kb
    assert iso == "US" and raw is not None and prov is not None
