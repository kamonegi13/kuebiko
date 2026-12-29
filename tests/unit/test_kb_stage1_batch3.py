"""Stage 1b 消費者 #8/#9/#10 配線・STIX 統一・local: 非漏えい・M-i 境界 DI テスト (KB-2-04)。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from src.cti.actor_normalizer import ActorAliasRegistry
from src.cti.ci_operator_roster import OperatorDef
from src.cti.geocoder import Geocoder, GeoPrecision
from src.cti.ingest_relevance import ingest_relevance_hint
from src.cti.stix.article import ArticleFacts, build_article_bundle
from src.cti.stix.objects import victim_org_object
from src.kb.resolver import KnowledgeResolver
from src.kb.stage1_consumers import append_kb_org_hq_points
from src.kb.store import KBStore
from src.storage.kb_schema import ensure_kb_schema


def _build_resolver(tmp_path: Path) -> KnowledgeResolver:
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
                "wd:Q11463",
                "wd:Q11463",
                "organization",
                "Adobe",
                "アドビ",
                "Adobe",
                "US",
                "technology",
                None,
                37.33,
                -121.89,
                0,
                "wikidata",
                40,
                "Q11463",
                ts,
            ),
        ],
    )
    con.executemany(
        "INSERT INTO kb_aliases VALUES (?,?,?,?,?,?)",
        [
            ("東京電力", "wd:Q333894", "東京電力", "label_ja", "ja", 40),
            ("tepco", "wd:Q333894", "TEPCO", "label_en", "en", 40),
            ("adobe", "wd:Q11463", "Adobe", "label_en", "en", 40),
        ],
    )
    con.execute(
        "INSERT INTO kb_meta VALUES ('wikidata','20261230','org_match_key:v1',2,'{}',?,'CC0','t')",
        (ts,),
    )
    con.commit()
    ov = tmp_path / "kb_overrides.yaml"
    ov.write_text(
        "entities:\n"
        "  - id: priv_hq\n"
        "    canonical_name: 秘密工場株式会社\n"
        "    country_iso: JP\n"
        "    sector_canonical: manufacturing\n",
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


def test_consumer8_ingest_jp_hint_and_boundary_di(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """消費者 #8: 英語フィード見出しの日本 CI 事業者を救済 + 境界 DI 非 None 確認。"""
    kb = _build_resolver(tmp_path)
    monkeypatch.setenv("KB_INGEST_JP_HINT", "0")
    h_off = ingest_relevance_hint(
        feed="BleepingComputer",
        title="TEPCO discloses network intrusion",
        summary_preview="Details emerging",
        kb=kb,
    )
    assert "jp:kb_org" not in h_off.reasons

    monkeypatch.setenv("KB_INGEST_JP_HINT", "1")
    with patch("src.kb.resolver.get_default_resolver", return_value=kb) as mock_get:
        h_on = ingest_relevance_hint(
            feed="BleepingComputer",
            title="TEPCO discloses network intrusion",
            summary_preview="Details emerging",
        )
        assert mock_get.called
        assert h_on.fired is True and "jp:kb_org" in h_on.reasons

    # 海外企業は救済しない
    h_us = ingest_relevance_hint(
        feed="BleepingComputer",
        title="Adobe discloses breach",
        summary_preview="Customer data",
        kb=kb,
    )
    assert "jp:kb_org" not in h_us.reasons


def test_consumer9_geo_org_hq_points_and_country_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """消費者 #9: KB_GEO_ORG_HQ=1 で未解決記事に ORG_HQ ピン付与、異国衝突・local: 除外。"""
    kb = _build_resolver(tmp_path)
    pt = Geocoder.org_from_kb("TEPCO", country_hint="JP", kb=kb)
    assert pt is not None and pt.precision == GeoPrecision.ORG_HQ
    assert pt.lat == pytest.approx(35.67)
    # 異国ヒント (US なのに TEPCO=JP) は誤国プロット防止で None
    assert Geocoder.org_from_kb("TEPCO", country_hint="US", kb=kb) is None

    # KB-V06 検出バグ回帰固定: "JP Morgan" が \bjp\b で JP 現地法人扱いされないこと
    from src.kb.collision import detect_local_subsidiary

    assert detect_local_subsidiary("JP Morgan") == (False, None)
    assert detect_local_subsidiary("Google Japan") == (True, "JP")

    monkeypatch.setenv("KB_GEO_ORG_HQ", "1")
    buckets: dict[tuple[float, float, str], dict[str, object]] = {}
    added = append_kb_org_hq_points(
        None,
        buckets,
        resolved_article_ids={"already_done"},
        org_rows=[
            {"article_id": "already_done", "raw_name": "TEPCO", "iso": "JP", "title": "skip"},
            {"article_id": "a2", "raw_name": "TEPCO", "iso": "JP", "title": "TEPCO incident"},
            {"article_id": "a3", "raw_name": "秘密工場株式会社", "iso": "JP", "title": "local"},
        ],
        kb=kb,
    )
    assert added == 1
    assert len(buckets) == 1
    only = next(iter(buckets.values()))
    assert only["precision"] == "org_hq" and only["article_ids"] == ["a2"]


def test_consumer10_stix_canonical_org_unifies_ja_en_and_blocks_local(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """消費者 #10: 日英同一組織を同一 STIX UUIDv5 へ統合、Wikidata QID 付与、local: 遮断。"""
    kb = _build_resolver(tmp_path)
    monkeypatch.setenv("KB_STIX_CANONICAL_ORG", "0")
    ja_off = victim_org_object("東京電力", kb=kb)
    en_off = victim_org_object("TEPCO", kb=kb)
    assert ja_off["id"] != en_off["id"]

    monkeypatch.setenv("KB_STIX_CANONICAL_ORG", "1")
    ja_on = victim_org_object("東京電力", kb=kb)
    en_on = victim_org_object("TEPCO", kb=kb)
    assert ja_on["id"] == en_on["id"]
    assert ja_on["external_references"][0]["source_name"] == "wikidata"
    assert ja_on["external_references"][0]["external_id"] == "Q333894"

    # M-i: build_article_bundle 境界が非 None kb を渡し、同一組織を 1 SDO に重複排除する
    facts = ArticleFacts(
        article_id="art-stix-1",
        title="TEPCO breach",
        url="https://example.test/1",
        summary="Summary",
        published="2026-12-30T00:00:00Z",
        victim_orgs=("東京電力", "TEPCO", "秘密工場株式会社"),
    )
    reg = ActorAliasRegistry()
    with patch("src.kb.resolver.get_default_resolver", return_value=kb) as mock_get:
        bundle = build_article_bundle(facts, reg)
        assert mock_get.called
    from src.cti.stix.core import PRODUCER_ID

    identities = [
        o for o in bundle["objects"] if o["type"] == "identity" and o["id"] != PRODUCER_ID
    ]
    ids = [o["id"] for o in identities]
    assert len(ids) == 2 and len(ids) == len(set(ids))  # 東京電力+TEPCO は 1 SDO に重複排除
    assert "local:" not in str(bundle)
