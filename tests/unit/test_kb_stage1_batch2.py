"""Stage 1b 消費者 #4 (KB_ORG_ALIAS_MERGE) / #5 (KB_VICTIM_DOMAIN_FILTER) テスト。"""

from __future__ import annotations

import sqlite3
from unittest.mock import patch

import pytest

from src.cti.ci_operator_roster import OperatorDef
from src.cti.ioc_victim_filter import is_victim_own_host
from src.eventnews.same_event import victims_conflict
from src.kb.resolver import KnowledgeResolver
from src.kb.stage1_consumers import (
    build_kb_same_entity_alias_mapping,
    kb_related_org_relaxes_veto,
    resolver_for_domain_filter,
)
from src.kb.store import KBStore
from src.storage.kb_schema import ensure_kb_schema


def _build_resolver() -> KnowledgeResolver:
    con = sqlite3.connect(":memory:")
    ensure_kb_schema(con, dialect="sqlite")
    ts = "2026-12-30T00:00:00+00:00"
    con.executemany(
        "INSERT INTO kb_entities VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "wd:Q333894",
                "wd:Q333894",
                "organization",
                "東京電力",
                "東京電力",
                "TEPCO",
                "JP",
                "energy",
                None,
                35.67,
                139.75,
                0,
                "wikidata",
                40,
                "Q333894",
                ts,
            ),
            (
                "wd:Q999001",
                "wd:Q999001",
                "organization",
                "東電パワーグリッド",
                "東電パワーグリッド",
                "TEPCO Power Grid",
                "JP",
                "energy",
                None,
                35.67,
                139.75,
                0,
                "wikidata",
                40,
                "Q999001",
                ts,
            ),
            (
                "wd:Q35765",
                "wd:Q35765",
                "government",
                "大阪市",
                "大阪市",
                "Osaka City",
                "JP",
                "government",
                None,
                34.69,
                135.50,
                0,
                "wikidata",
                40,
                "Q35765",
                ts,
            ),
        ],
    )
    con.executemany(
        "INSERT INTO kb_aliases VALUES (?,?,?,?,?,?)",
        [
            ("東京電力", "wd:Q333894", "東京電力", "label_ja", "ja", 40),
            ("tepco", "wd:Q333894", "TEPCO", "label_en", "en", 40),
            ("東電パワーグリッド", "wd:Q999001", "東電パワーグリッド", "label_ja", "ja", 40),
            ("tepcopowergrid", "wd:Q999001", "TEPCO Power Grid", "label_en", "en", 40),
            ("大阪市", "wd:Q35765", "大阪市", "label_ja", "ja", 40),
        ],
    )
    con.executemany(
        "INSERT INTO kb_entity_domains VALUES (?,?,?,?,?)",
        [
            ("wd:Q333894", "www.tepco.co.jp", "tepco.co.jp", 0, "wikidata"),
            ("wd:Q35765", "city.osaka.lg.jp", "osaka.lg.jp", 0, "wikidata"),
        ],
    )
    con.execute(
        "INSERT INTO kb_relations VALUES ('wd:Q999001','subsidiary_of','wd:Q333894','wikidata',?)",
        (ts,),
    )
    con.execute(
        "INSERT INTO kb_meta VALUES ('wikidata','20261230','org_match_key:v1',3,'{}',?,'CC0','t')",
        (ts,),
    )
    con.commit()
    ops = (OperatorDef(id="tepco", canonical="東京電力", aliases=("TEPCO",), sector="electricity"),)
    store = KBStore(
        shared_con=con,
        dialect="sqlite",
        allow_local_overrides=False,
        operators_loader=lambda: ops,
    )
    return KnowledgeResolver(store)


def test_consumer4_same_entity_only_in_alias_map_and_related_org_veto_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """消費者 #4 (C3): same_entity のみ AliasMap へ入り、related_org は入らない。"""
    kb = _build_resolver()
    monkeypatch.setenv("KB_ORG_ALIAS_MERGE", "0")
    assert victims_conflict(["東京電力"], ["TEPCO"], kb=kb) is True

    monkeypatch.setenv("KB_ORG_ALIAS_MERGE", "1")
    assert victims_conflict(["東京電力"], ["TEPCO"], kb=kb) is False
    amap = build_kb_same_entity_alias_mapping(["東京電力", "TEPCO", "東電パワーグリッド"], kb=kb)
    assert "東京電力" in amap or "tepco" in amap
    assert "東電パワーグリッド" not in amap
    assert victims_conflict(["東電パワーグリッド"], ["東京電力"], kb=kb) is True
    assert kb_related_org_relaxes_veto("東電パワーグリッド", "東京電力", kb=kb) is True


def test_consumer5_victim_domain_filter_lgjp_strict_and_hosting_cue_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """消費者 #5 (H6): 公式ドメイン除外・lg.jp 完全一致・悪性ホスティング文脈保護。"""
    kb = _build_resolver()
    monkeypatch.setenv("KB_VICTIM_DOMAIN_FILTER", "1")

    assert (
        is_victim_own_host(
            "portal.tepco.co.jp", victim_orgs=["東京電力"], context_texts=("不正アクセス",), kb=kb
        )
        == "東京電力"
    )
    assert (
        is_victim_own_host(
            "portal.tepco.co.jp",
            victim_orgs=["東京電力"],
            context_texts=("watering hole serving malware",),
            kb=kb,
        )
        is None
    )
    assert is_victim_own_host("city.osaka.lg.jp", victim_orgs=["大阪市"], kb=kb) == "大阪市"
    assert is_victim_own_host("pref.osaka.lg.jp", victim_orgs=["大阪市"], kb=kb) is None


def test_persistence_domain_boundary_di(monkeypatch: pytest.MonkeyPatch) -> None:
    """M-i: resolver_for_domain_filter が KB_VICTIM_DOMAIN_FILTER 有効時に非 None kb を返す。"""
    kb = _build_resolver()
    monkeypatch.setenv("KB_VICTIM_DOMAIN_FILTER", "0")
    assert resolver_for_domain_filter() is None

    monkeypatch.setenv("KB_VICTIM_DOMAIN_FILTER", "shadow")
    with patch("src.kb.resolver.get_default_resolver", return_value=kb) as mock_get:
        assert resolver_for_domain_filter() is kb
        assert mock_get.called
