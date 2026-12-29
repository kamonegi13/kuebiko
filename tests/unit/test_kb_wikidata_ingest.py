"""Wikidata KB 取込・QID 検証・多値属性規則の単体テスト (KB-1-02)。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import yaml

from src.kb.normalize import (
    detect_legal_form_jurisdiction,
    extract_host_and_reg_domain,
    is_full_host_only,
)
from src.kb.wikidata_ingest import (
    DEFAULT_SECTOR_MAP_PATH,
    apply_wikidata_rows,
    assert_live_qid_labels,
    build_wikidata_bundle,
    check_group_count_guards,
    load_sector_map,
    load_valid_country_isos,
)
from src.storage.kb_schema import ensure_kb_schema


def test_sector_map_canonical_values_exist_in_victim_sectors_yaml() -> None:
    """H9: kb_wikidata_sector_map.yaml の全非 NULL canonical が victim_sectors.yaml に存在。"""
    sec_yaml = yaml.safe_load(Path("config/cti/victim_sectors.yaml").read_text(encoding="utf-8"))
    valid_sectors = set(sec_yaml["canonical"].keys())
    smap = load_sector_map(DEFAULT_SECTOR_MAP_PATH)
    for t in smap.entity_types:
        if t.canonical is not None:
            assert t.canonical in valid_sectors, f"invalid sector on {t.qid}: {t.canonical}"
    for qid, spec in smap.industry_map.items():
        if spec.canonical is not None:
            assert spec.canonical in valid_sectors, f"invalid sector on {qid}: {spec.canonical}"


def test_qid_label_assertion_passes_and_aborts_on_mismatch() -> None:
    """C1: 1 件でもラベル不一致があれば即座に ValueError で中断する。"""
    expected = {"Q1058914": "software company", "Q22687": "bank"}
    assert_live_qid_labels(expected, {"Q1058914": "Software Company", "Q22687": "bank"})
    with pytest.raises(ValueError, match="Q1058914"):
        assert_live_qid_labels(expected, {"Q1058914": "energy company", "Q22687": "bank"})
    with pytest.raises(ValueError, match="missing live label"):
        assert_live_qid_labels(expected, {"Q22687": "bank"})


def test_domain_and_legal_form_helpers() -> None:
    assert extract_host_and_reg_domain("https://www.city.osaka.lg.jp/top") == (
        "city.osaka.lg.jp",
        "osaka.lg.jp",
        False,
    )
    assert is_full_host_only("city.osaka.lg.jp") is True
    assert is_full_host_only("sony.co.jp") is False
    assert extract_host_and_reg_domain("https://sites.google.com/view/foo") == (
        "sites.google.com",
        "google.com",
        True,
    )
    has_lf, juris = detect_legal_form_jurisdiction("グーグル合同会社")
    assert has_lf is True and juris == frozenset({"JP"})
    has_inc, juris_inc = detect_legal_form_jurisdiction("Apex Inc.")
    assert has_inc is True and juris_inc == frozenset()


def test_multivalue_rules_and_sqlite_roundtrip() -> None:
    """H5: P17/P452/P749/P856/P1366 の多値・終了・政府階層規則と DB 投入を検証。"""
    smap = load_sector_map(DEFAULT_SECTOR_MAP_PATH)
    valid_isos = load_valid_country_isos()
    bundle = build_wikidata_bundle(
        sector_map=smap,
        valid_isos=valid_isos,
        base_rows=[
            {
                "qid": "http://www.wikidata.org/entity/Q1",
                "type_qid": "Q22687",
                "lat": 35.68,
                "lon": 139.76,
                "nta_corp_number": "1234567890123",
                "dissolved": False,
            },
            {"qid": "Q2", "type_qid": "Q4830453", "dissolved": False},
            {"qid": "Q3", "type_qid": "Q327333", "dissolved": False},
            {"qid": "Q4", "type_qid": "Q327333", "dissolved": False},
            {"qid": "Q5", "type_qid": "Q1058914", "dissolved": True},
        ],
        label_rows=[
            {"qid": "Q1", "value": "サンプル銀行", "lang": "ja", "kind": "label"},
            {"qid": "Q1", "value": "Sample Bank", "lang": "en", "kind": "label"},
            {"qid": "Q1", "value": "SBK", "lang": "en", "kind": "alt"},
            {"qid": "Q2", "value": "MultiCorp", "lang": "en", "kind": "label"},
            {"qid": "Q3", "value": "Agency Child", "lang": "en", "kind": "label"},
            {"qid": "Q4", "value": "Ministry Parent", "lang": "en", "kind": "label"},
            {"qid": "Q5", "value": "OldSoft", "lang": "en", "kind": "label"},
        ],
        country_rows=[
            # Q1: 終了国 US は除外され JP 一意
            {"qid": "Q1", "iso": "US", "ended": True},
            {"qid": "Q1", "iso": "JP", "ended": False},
            # Q2: 2 か国残存 → NULL
            {"qid": "Q2", "iso": "US", "ended": False},
            {"qid": "Q2", "iso": "GB", "ended": False},
        ],
        industry_rows=[
            # Q2: 2 業種割れ → NULL
            {"qid": "Q2", "industry_qid": "Q418"},
            {"qid": "Q2", "industry_qid": "Q2151621"},
        ],
        parent_rows=[
            # 企業同士の有効親子は登録
            {"qid": "Q2", "parent_qid": "Q1", "ended": False},
            # 政府階層は除外 (H5)
            {"qid": "Q3", "parent_qid": "Q4", "ended": False},
            # 終了した親子は除外
            {"qid": "Q5", "parent_qid": "Q1", "ended": True},
        ],
        website_rows=[
            {"qid": "Q1", "url": "https://www.samplebank.co.jp/"},
            {"qid": "Q1", "url": "https://sites.google.com/view/sample"},
        ],
        replaced_rows=[
            # Q5 は解散済かつ 1 件一意なので renamed_to 登録
            {"qid": "Q5", "replaced_by_qid": "Q2"},
            # Q1 は未解散なので除外
            {"qid": "Q1", "replaced_by_qid": "Q2"},
        ],
    )
    ent_by_id = {e["entity_id"]: e for e in bundle.entities}
    assert ent_by_id["wd:Q1"]["country_iso"] == "JP"
    assert ent_by_id["wd:Q1"]["sector_canonical"] == "financial"
    assert ent_by_id["wd:Q2"]["country_iso"] is None
    assert ent_by_id["wd:Q2"]["sector_canonical"] is None
    rel_keys = {(r[0], r[1], r[2]) for r in bundle.relations}
    assert ("wd:Q2", "subsidiary_of", "wd:Q1") in rel_keys
    assert ("wd:Q3", "subsidiary_of", "wd:Q4") not in rel_keys
    assert ("wd:Q5", "renamed_to", "wd:Q2") in rel_keys
    assert ("wd:Q1", "renamed_to", "wd:Q2") not in rel_keys

    # SQLite 投入往復確認
    con = sqlite3.connect(":memory:")
    ensure_kb_schema(con, dialect="sqlite")
    stats = apply_wikidata_rows(con, bundle, version_tag="20261229")
    assert stats["entities"] == 5
    assert stats["domains"] == 2
    shared = con.execute(
        "SELECT is_shared_host FROM kb_entity_domains WHERE full_host = 'sites.google.com'"
    ).fetchone()
    assert shared is not None and shared[0] == 1


def test_group_count_guard_enforces_min_and_90pct_floor() -> None:
    smap = load_sector_map(DEFAULT_SECTOR_MAP_PATH)
    full = {t.qid: max(t.min_rows, 100) for t in smap.entity_types}
    check_group_count_guards(smap, full, full)
    dropped = dict(full)
    dropped["Q22687"] = 800  # < 90% of 1000
    with pytest.raises(ValueError, match="Q22687"):
        check_group_count_guards(smap, dropped, full)
