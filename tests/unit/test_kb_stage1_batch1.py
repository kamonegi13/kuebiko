"""Stage 1b 消費者 #3 (KB_JAPAN_EVIDENCE)・由来楽観ロック巻戻し・境界 DI テスト。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from src.assessment.claim_guard import claim_mentions_subject
from src.assessment.revision_grounding import has_japan_link
from src.cti.ci_operator_roster import OperatorDef
from src.cti.japan_evidence import has_japan_org_or_city_evidence
from src.kb.provenance import get_prev_values, record_provenance, revert_consumer_rows
from src.kb.resolver import KnowledgeResolver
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
    """H-E: 由来記録・前値読出・楽観ロック巻戻しが連動して動作する。"""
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

    prev = get_prev_values(con, ["a1"], "victim_country_iso")
    assert prev == {"a1": None}

    rep = revert_consumer_rows(
        con, consumer="victim_country", since_iso="2026-12-29T00:00:00+00:00", apply=True
    )
    assert rep.reverted == 1 and rep.skipped_modified == 0
    row = con.execute("SELECT victim_country_iso FROM articles WHERE article_id = 'a1'").fetchone()
    assert row["victim_country_iso"] is None
    assert get_prev_values(con, ["a1"], "victim_country_iso") == {}
