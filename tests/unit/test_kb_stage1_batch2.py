"""Stage 1b 消費者 #4/#5/#6/#7 配線・安全ガード・M-i 境界 DI テスト (KB-2-03)。"""

from __future__ import annotations

import sqlite3
from unittest.mock import patch

import pytest

from src.assessment.claim_grounding import GroundingSources, check_grounding
from src.cti.ci_operator_roster import OperatorDef
from src.cti.ioc_victim_filter import is_victim_own_host
from src.cti.victim_org_filter import is_vendor_noise
from src.eventnews.same_event import victims_conflict
from src.kb.resolver import KnowledgeResolver
from src.kb.stage1_consumers import (
    build_kb_same_entity_alias_mapping,
    kb_related_org_relaxes_veto,
)
from src.kb.store import KBStore
from src.pipeline.persistence import persisted_entities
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
            (
                "wd:Q555001",
                "wd:Q555001",
                "organization",
                "Ivanti",
                None,
                "Ivanti",
                "US",
                "technology",
                None,
                None,
                None,
                0,
                "wikidata",
                40,
                "Q555001",
                ts,
            ),
            (
                "vendor:ivanti",
                "wd:Q555001",
                "vendor",
                "ivanti",
                None,
                "ivanti",
                None,
                "technology",
                None,
                None,
                None,
                50,
                "nvd_cpe",
                50,
                "ivanti",
                ts,
            ),
            (
                "prod:ivanti:connectsecure",
                "prod:ivanti:connectsecure",
                "product",
                "connect_secure",
                None,
                "connect_secure",
                None,
                None,
                None,
                None,
                None,
                20,
                "nvd_cpe",
                50,
                "ivanti:connect_secure",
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
            ("ivanti", "wd:Q555001", "Ivanti", "label_en", "en", 40),
            ("ivanti", "vendor:ivanti", "ivanti", "canonical", "en", 50),
            (
                "ivanticonnectsecure",
                "prod:ivanti:connectsecure",
                "ivanti connect_secure",
                "canonical",
                "en",
                50,
            ),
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
        "INSERT INTO kb_meta VALUES ('wikidata','20261230','org_match_key:v1',4,'{}',?,'CC0','t')",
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
    # 同一エンティティ (東京電力 <-> TEPCO) は衝突解除 + AliasMap 注入
    assert victims_conflict(["東京電力"], ["TEPCO"], kb=kb) is False
    amap = build_kb_same_entity_alias_mapping(["東京電力", "TEPCO", "東電パワーグリッド"], kb=kb)
    assert "東京電力" in amap or "tepco" in amap
    # 親子関係 (東電パワーグリッド <-> 東京電力) は AliasMap に絶対入らない
    assert "東電パワーグリッド" not in amap
    assert victims_conflict(["東電パワーグリッド"], ["東京電力"], kb=kb) is True
    # 親子関係は AN-20 拒否緩和専用ヘルパのみ True
    assert kb_related_org_relaxes_veto("東電パワーグリッド", "東京電力", kb=kb) is True


def test_consumer5_victim_domain_filter_lgjp_strict_and_hosting_cue_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """消費者 #5 (H6): 公式ドメイン除外・lg.jp 完全一致・悪性ホスティング文脈保護。"""
    kb = _build_resolver()
    monkeypatch.setenv("KB_VICTIM_DOMAIN_FILTER", "1")

    # 日本語名 "東京電力" でも KB 公式ドメイン tepco.co.jp を除外できる
    assert (
        is_victim_own_host(
            "portal.tepco.co.jp", victim_orgs=["東京電力"], context_texts=("不正アクセス",), kb=kb
        )
        == "東京電力"
    )
    # 悪性改ざん/水飲み場文脈がある場合は絶対に除外しない (H6)
    assert (
        is_victim_own_host(
            "portal.tepco.co.jp",
            victim_orgs=["東京電力"],
            context_texts=("watering hole serving malware",),
            kb=kb,
        )
        is None
    )
    # lg.jp は完全ホスト一致のみ (pref.osaka.lg.jp は 大阪市 city.osaka.lg.jp と一致しない)
    assert is_victim_own_host("city.osaka.lg.jp", victim_orgs=["大阪市"], kb=kb) == "大阪市"
    assert is_victim_own_host("pref.osaka.lg.jp", victim_orgs=["大阪市"], kb=kb) is None


def test_consumer6_vendor_noise_filter_article_product_only_and_breach_protected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """消費者 #6 (H7): 記事内 CVE/製品ベンダー限定で除去し、breach/incident は絶対保護。"""
    kb = _build_resolver()
    monkeypatch.setenv("KB_VENDOR_NOISE_FILTER", "1")

    # 記事内 affected_products が Ivanti Connect Secure の vuln 記事 → Ivanti はノイズ除去
    assert (
        is_vendor_noise(
            "Ivanti",
            "vulnerability",
            article_products=["Ivanti Connect Secure"],
            kb=kb,
        )
        is True
    )
    # 記事内製品・ベンダーに無関係な組織 (東京電力) は除去しない
    assert (
        is_vendor_noise(
            "東京電力",
            "vulnerability",
            article_products=["Ivanti Connect Secure"],
            kb=kb,
        )
        is False
    )
    # breach / incident ではベンダー自身の侵害を保護するため常に False
    assert (
        is_vendor_noise(
            "Ivanti",
            "breach",
            article_products=["Ivanti Connect Secure"],
            kb=kb,
        )
        is False
    )

    # M-i: persisted_entities 境界が旗 ON 時に resolver_for_vendor_filter() を非 None 注入する
    with patch("src.kb.resolver.get_default_resolver", return_value=kb) as mock_get:
        _, _, vorgs = persisted_entities(
            {"victim_orgs": ["Ivanti", "東京電力"], "affected_products": ["Ivanti Connect Secure"]},
            "breaking",
            category="vulnerability",
        )
        assert mock_get.called
        assert "東京電力" in vorgs


def test_consumer7_grounding_aliases_same_entity_only_not_related(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """消費者 #7: KB_GROUNDING_ALIASES=1 で同一実体別名 (TEPCO <-> 東京電力) のみ許容。"""
    kb = _build_resolver()
    monkeypatch.setenv("KB_GROUNDING_ALIASES", "0")
    r_off = check_grounding("TEPCO が発表", GroundingSources(text="東京電力が発表"), kb=kb)
    assert "TEPCO" in r_off.violations

    monkeypatch.setenv("KB_GROUNDING_ALIASES", "1")
    r_on = check_grounding("TEPCO が発表", GroundingSources(text="東京電力が発表"), kb=kb)
    assert r_on.violations == ()

    # 親子別実体 (東電パワーグリッド) は別名として許容しない
    r_rel = check_grounding(
        "TEPCO Power Grid が発表", GroundingSources(text="東京電力が発表"), kb=kb
    )
    assert len(r_rel.violations) > 0
