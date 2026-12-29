"""統一解決器・クラスタ統合・スナップショット・楽観ロック巻戻しの単体テスト (KB-1-05)。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.cti.ci_operator_roster import OperatorDef
from src.kb.collision import is_distinctive_name
from src.kb.models import ResolutionContext
from src.kb.normalize import NORM_VERSION, org_match_key
from src.kb.nta_ingest import build_nta_sqlite
from src.kb.nta_store import NTAStore
from src.kb.provenance import get_prev_values, record_provenance, revert_consumer_rows
from src.kb.reconcile import reconcile_clusters_in_conn
from src.kb.resolver import KnowledgeResolver
from src.kb.snapshot import create_kb_snapshot
from src.kb.store import KBStore, SnapshotKBStore
from src.storage.kb_schema import ensure_kb_schema


def _seed_tier_b(con: sqlite3.Connection) -> None:
    ensure_kb_schema(con, dialect="sqlite")
    ts = "2026-12-29T00:00:00+00:00"
    con.executemany(
        "INSERT INTO kb_entities VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            # 東京電力 (Wikidata) — Tier A ci:tepco と same_as 統合予定
            (
                "wd:Q333519",
                "wd:Q333519",
                "organization",
                "東京電力",
                "東京電力",
                "TEPCO",
                "JP",
                "energy",
                "1010001008844",
                35.67,
                139.76,
                0,
                "wikidata",
                40,
                "Q333519",
                ts,
            ),
            # 子会社 (subsidiary_of wd:Q333519)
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
                139.76,
                0,
                "wikidata",
                40,
                "Q999001",
                ts,
            ),
            # Google (US)
            (
                "wd:Q95",
                "wd:Q95",
                "organization",
                "Google",
                "グーグル",
                "Google",
                "US",
                "technology",
                None,
                37.42,
                -122.08,
                0,
                "wikidata",
                40,
                "Q95",
                ts,
            ),
            # 疎な Wikidata 1 件のみの短名企業 (Apex=homonym / Bexco=非homonym短名 / 星光)
            (
                "wd:Q888001",
                "wd:Q888001",
                "organization",
                "Apex",
                None,
                "Apex",
                "US",
                "technology",
                None,
                None,
                None,
                0,
                "wikidata",
                40,
                "Q888001",
                ts,
            ),
            (
                "wd:Q888010",
                "wd:Q888010",
                "organization",
                "Bexco",
                None,
                "Bexco",
                "US",
                "technology",
                None,
                None,
                None,
                0,
                "wikidata",
                40,
                "Q888010",
                ts,
            ),
            (
                "wd:Q888002",
                "wd:Q888002",
                "organization",
                "星光",
                "星光",
                None,
                "JP",
                "manufacturing",
                None,
                None,
                None,
                0,
                "wikidata",
                40,
                "Q888002",
                ts,
            ),
            # 同名異自治体 (東京都府中市 & 広島県府中市 -> 両方 JP)
            (
                "nta_gov:1000020132063",
                "nta_gov:1000020132063",
                "government",
                "府中市",
                "府中市",
                None,
                "JP",
                "government",
                "1000020132063",
                None,
                None,
                0,
                "nta_gov",
                35,
                "1000020132063",
                ts,
            ),
            (
                "nta_gov:5000020342084",
                "nta_gov:5000020342084",
                "government",
                "府中市",
                "府中市",
                None,
                "JP",
                "government",
                "5000020342084",
                None,
                None,
                0,
                "nta_gov",
                35,
                "5000020342084",
                ts,
            ),
            # 岡山・中国銀行 (JP) vs Bank of China (CN)
            (
                "wd:Q790068",
                "wd:Q790068",
                "organization",
                "中国銀行",
                "中国銀行",
                "Bank of China",
                "CN",
                "financial",
                None,
                39.9,
                116.4,
                0,
                "wikidata",
                40,
                "Q790068",
                ts,
            ),
            # 大阪市 vs 大阪府 (lg.jp full_host 厳格一致テスト)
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
                "wd:Q122723",
                "wd:Q122723",
                "government",
                "大阪府",
                "大阪府",
                "Osaka Prefecture",
                "JP",
                "government",
                None,
                34.68,
                135.52,
                0,
                "wikidata",
                40,
                "Q122723",
                ts,
            ),
            # NVD 製品 (組織名衝突分離)
            (
                "prod:cisco:edge",
                "prod:cisco:edge",
                "product",
                "edge",
                None,
                "edge",
                None,
                None,
                None,
                None,
                None,
                10,
                "nvd_cpe",
                50,
                "cisco:edge",
                ts,
            ),
        ],
    )
    aliases = [
        (org_match_key("東京電力"), "wd:Q333519", "東京電力", "label_ja", "ja", 40),
        (org_match_key("TEPCO"), "wd:Q333519", "TEPCO", "label_en", "en", 40),
        (
            org_match_key("東電パワーグリッド"),
            "wd:Q999001",
            "東電パワーグリッド",
            "label_ja",
            "ja",
            40,
        ),
        (org_match_key("TEPCO Power Grid"), "wd:Q999001", "TEPCO Power Grid", "label_en", "en", 40),
        (org_match_key("グーグル"), "wd:Q95", "グーグル", "label_ja", "ja", 40),
        (org_match_key("Google"), "wd:Q95", "Google", "label_en", "en", 40),
        (org_match_key("Apex"), "wd:Q888001", "Apex", "label_en", "en", 40),
        (org_match_key("Bexco"), "wd:Q888010", "Bexco", "label_en", "en", 40),
        (org_match_key("星光"), "wd:Q888002", "星光", "label_ja", "ja", 40),
        (org_match_key("府中市"), "nta_gov:1000020132063", "府中市", "label_ja", "ja", 35),
        (org_match_key("府中市"), "nta_gov:5000020342084", "府中市", "label_ja", "ja", 35),
        (org_match_key("中国銀行"), "wd:Q790068", "中国銀行", "label_ja", "ja", 40),
        (org_match_key("大阪市"), "wd:Q35765", "大阪市", "label_ja", "ja", 40),
        (org_match_key("大阪府"), "wd:Q122723", "大阪府", "label_ja", "ja", 40),
        (org_match_key("edge"), "prod:cisco:edge", "edge", "canonical", "en", 50),
    ]
    con.executemany("INSERT INTO kb_aliases VALUES (?,?,?,?,?,?)", aliases)
    con.executemany(
        "INSERT INTO kb_entity_domains VALUES (?,?,?,?,?)",
        [
            ("wd:Q333519", "tepco.co.jp", "tepco.co.jp", 0, "wikidata"),
            ("wd:Q35765", "city.osaka.lg.jp", "osaka.lg.jp", 0, "wikidata"),
            ("wd:Q122723", "pref.osaka.lg.jp", "osaka.lg.jp", 0, "wikidata"),
            ("wd:Q95", "sites.google.com", "google.com", 1, "wikidata"),
        ],
    )
    con.execute(
        "INSERT INTO kb_relations VALUES "
        "('wd:Q999001', 'subsidiary_of', 'wd:Q333519', 'wikidata', ?)",
        (ts,),
    )
    con.execute(
        "INSERT INTO kb_meta VALUES ('wikidata', '20261229', ?, 10, '{}', ?, 'CC0-1.0', '')",
        (NORM_VERSION, ts),
    )
    con.execute("INSERT INTO geo_cities VALUES ('JP', 'okayama', 34.66, 133.93, 720000)")
    con.execute("INSERT INTO geo_admin1 VALUES ('US', 'georgia', 'GA', 33.75, -84.39, 10700000)")
    con.commit()


def test_per_field_merge_same_entity_and_related_org(tmp_path: Path) -> None:
    """C2 / C3: Tier A/B の項目別マージと same_entity / related_org 分離。"""
    con = sqlite3.connect(":memory:")
    _seed_tier_b(con)
    links = tmp_path / "links.yaml"
    links.write_text("links:\n  - src: ci:tepco\n    dst: wd:Q333519\n", encoding="utf-8")

    ops = (
        OperatorDef(
            id="tepco", canonical="東京電力", aliases=("東京電力HD",), sector="electricity"
        ),
        OperatorDef(id="chugoku_bank", canonical="中国銀行", aliases=(), sector="finance"),
    )
    store = KBStore(
        shared_con=con,
        dialect="sqlite",
        allow_local_overrides=False,
        curated_links_path=links,
        operators_loader=lambda: ops,
    )
    resolver = KnowledgeResolver(store)

    # C2: ci:tepco + wd:Q333519 が項目別マージ (CI 旗・本社座標・公式ドメイン・英語名)
    r_ja = resolver.resolve_org("東京電力")
    assert r_ja.kind == "entity" and r_ja.confidence == "high"
    assert r_ja.entity is not None
    assert r_ja.entity.is_critical_infra is True
    assert r_ja.entity.hq_lat == pytest.approx(35.67)
    assert "tepco.co.jp" in r_ja.entity.website_hosts
    assert "TEPCO" in r_ja.entity.aliases

    # C3: 同一クラスタ → same_entity=True、親子会社 → same_entity=False かつ related_org=True
    assert resolver.same_entity("東京電力", "TEPCO") == (True, "same_cluster")
    assert resolver.same_entity("東京電力", "東電パワーグリッド")[0] is False
    assert resolver.related_org("東京電力", "東電パワーグリッド") == (True, "subsidiary_of")


def test_homonym_legal_form_distinctive_name_and_same_country_guards(tmp_path: Path) -> None:
    """C4 / H-C / C-A: homonym_risk・legal_form 制限・distinctive_name 計測・同一国複数候補。"""
    con = sqlite3.connect(":memory:")
    _seed_tier_b(con)
    ops = (OperatorDef(id="chugoku_bank", canonical="中国銀行", aliases=(), sector="finance"),)
    store = KBStore(
        shared_con=con,
        dialect="sqlite",
        allow_local_overrides=False,
        operators_loader=lambda: ops,
    )
    resolver = KnowledgeResolver(store)

    # C4: 中国銀行は Tier A にあっても文脈無しでは棄権
    r_chugoku = resolver.resolve_org("中国銀行")
    assert r_chugoku.kind == "ambiguous"
    assert resolver.is_japan_entity("中国銀行") is False

    # H-C: distinctive_name は法人格除去後の norm_key で計測
    assert is_distinctive_name("Apex Inc.", org_match_key("Apex Inc.")) is False
    assert is_distinctive_name("星光株式会社", org_match_key("星光株式会社")) is False
    assert is_distinctive_name("Delta Corp.", org_match_key("Delta Corp.")) is False

    # H-C / C4: Apex Inc. は homonym_risk 該当のため棄権 (ambiguous / low)
    r_apex = resolver.resolve_org("Apex Inc.")
    assert r_apex.kind == "ambiguous" and r_apex.confidence == "low"
    assert resolver.same_entity("Apex Inc.", "Apex")[0] is False

    # H-C: 非 homonym の疎な短名 ("Bexco Inc.", norm_key len=5) は medium 止まり
    r_bexco = resolver.resolve_org("Bexco Inc.")
    assert r_bexco.kind == "entity" and r_bexco.confidence == "medium"
    assert resolver.same_entity("Bexco Inc.", "Bexco")[0] is False

    # H-C: 未登録短名 + 株式会社 ("星光株式会社") は法域一致 country_only のみ (entity high 禁止)
    r_seiko = resolver.resolve_org("星光株式会社")
    assert r_seiko.kind == "country_only" and r_seiko.country_only_iso == "JP"
    assert r_seiko.entity is None
    assert resolver.same_entity("星光株式会社", "星光")[0] is False

    # H-C: 日本法人格 × 外資候補 ("グーグル合同会社") は現地法人 JP (country_only)
    r_ggl = resolver.resolve_org("グーグル合同会社")
    assert r_ggl.kind == "country_only" and r_ggl.country_only_iso == "JP"
    assert r_ggl.is_local_subsidiary is True and r_ggl.subsidiary_country_iso == "JP"
    assert r_ggl.entity is None

    # C-A: 同一国内の複数候補 (府中市 = 東京/広島) は country_only='JP' (entity_id=None)
    r_fuchu = resolver.resolve_org("府中市")
    assert r_fuchu.kind == "country_only" and r_fuchu.country_only_iso == "JP"
    assert resolver.same_entity("府中市", "府中市")[0] is False

    # 製品 (prod:cisco:edge) は resolve_org に混入しない
    assert resolver.resolve_org("edge").kind == "miss"
    assert resolver.resolve_product("edge").kind == "entity"


def test_tier_c_nta_pref_intersection_domain_and_place_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M-d / H6 / H8: Tier C 都道府県交差、lg.jp full_host 厳格一致、Georgia 国名衝突遮断。"""
    con = sqlite3.connect(":memory:")
    _seed_tier_b(con)
    nta_db = tmp_path / "nta.sqlite"
    cols = [""] * 26
    cols[1], cols[6], cols[8], cols[13] = "3010001000099", "難波機械製作所株式会社", "301", "27"
    build_nta_sqlite([cols], nta_db, version_tag="20261228")
    nta_store = NTAStore(nta_db, ttl_seconds=0.0)
    store = KBStore(
        shared_con=con, dialect="sqlite", allow_local_overrides=False, operators_loader=lambda: ()
    )
    resolver = KnowledgeResolver(store, nta_store=nta_store)

    monkeypatch.setenv("KB_NTA_FALLBACK", "1")
    # M-d: 東京 (13) デイトラインだけでは大阪 (27) の会社に発火しない
    assert (
        resolver.resolve_org(
            "難波機械製作所", ctx=ResolutionContext(jp_pref_codes=frozenset({"13"}))
        ).kind
        == "miss"
    )
    # M-d: 大阪 (27) 共起なら country_only='JP' で発火
    hit = resolver.resolve_org(
        "難波機械製作所", ctx=ResolutionContext(jp_pref_codes=frozenset({"27"}))
    )
    assert hit.kind == "country_only" and hit.country_only_iso == "JP"
    # 日本法人格付きなら単独でも発火
    hit_lf = resolver.resolve_org("難波機械製作所株式会社")
    assert hit_lf.kind == "country_only" and hit_lf.country_only_iso == "JP"
    nta_store.close()

    # H6: city.osaka.lg.jp と pref.osaka.lg.jp は full_host 完全一致で分離、sites.google.com は拒否
    d_city = resolver.resolve_domain("https://www.city.osaka.lg.jp/index.html")
    d_pref = resolver.resolve_domain("https://pref.osaka.lg.jp/")
    assert d_city.entity is not None and d_city.entity.cluster_id == "wd:Q35765"
    assert d_pref.entity is not None and d_pref.entity.cluster_id == "wd:Q122723"
    assert resolver.resolve_domain("https://sites.google.com/view/phish").kind == "miss"

    # H8: Georgia は国名衝突のため country_iso 未指定の逆引きを棄権
    pl = resolver.resolve_place("Georgia")
    assert pl.country_iso is None and pl.abstain_reason == "country_name_collision"


def test_missing_table_failopen_ttl_recovery_reconcile_snapshot_and_revert(tmp_path: Path) -> None:
    """H11 / M-b / C-A / H-E: 表不在フェイルオープン・TTL復帰・統合・スナップショット・巻戻し。"""
    con = sqlite3.connect(":memory:")
    # kb_* 表が存在しない状態でも例外を投げず通常クエリが壊れない (H11)
    con.execute("CREATE TABLE articles (article_id TEXT PRIMARY KEY, victim_country_iso TEXT)")
    con.execute("INSERT INTO articles VALUES ('a1', NULL), ('a2', NULL)")
    con.commit()

    store = KBStore(
        shared_con=con,
        dialect="sqlite",
        allow_local_overrides=False,
        ttl_seconds=0.0,
        operators_loader=lambda: (),
    )
    assert store.tier_b_available is False
    # 直後の通常クエリも正常
    assert con.execute("SELECT COUNT(*) FROM articles").fetchone() == (2,)

    # 表を後から作成 → TTL 再検査で自動復帰 (M-b)
    _seed_tier_b(con)
    assert store.tier_b_available is True

    # C-A: reconcile_clusters が法人番号・curated links で統合
    con.execute(
        "INSERT INTO kb_entities VALUES "
        "('nta_gov:1010001008844','nta_gov:1010001008844','government','東京電力庁','東京電力庁',NULL,'JP','government','1010001008844',NULL,NULL,0,'nta_gov',35,'1010001008844','2026-12-29')"
    )
    con.commit()
    rep = reconcile_clusters_in_conn(con, curated_links_path=tmp_path / "empty.yaml", apply=True)
    assert rep.corp_links == 1
    cid = con.execute(
        "SELECT cluster_id FROM kb_entities WHERE entity_id='nta_gov:1010001008844'"
    ).fetchone()
    assert cid == ("wd:Q333519",)

    # H-E: 不変スナップショット作成 → SnapshotKBStore から完全復元
    snap = create_kb_snapshot(con, snapshot_dir=tmp_path / "snaps", write_archive=True)
    assert Path(snap.archive_path).exists()
    snap_store = SnapshotKBStore(Path(snap.archive_path))
    assert snap_store.tier_b_available is True
    assert snap_store.snapshot_id == snap.snapshot_id
    snap_store.close()

    # H-E / H-G: provenance 記録 → prev_value 読出 → 楽観ロック巻戻し (編集済行はスキップ)
    con.execute("UPDATE articles SET victim_country_iso = 'JP' WHERE article_id IN ('a1', 'a2')")
    record_provenance(
        con,
        article_id="a1",
        consumer="victim_country",
        field="victim_country_iso",
        prev_value=None,
        new_value="JP",
        value_source="kb_wikidata",
        kb_rule="kb_org_high",
        snapshot_id=snap.snapshot_id,
        applied_at="2026-12-29T10:00:00+00:00",
    )
    record_provenance(
        con,
        article_id="a2",
        consumer="victim_country",
        field="victim_country_iso",
        prev_value=None,
        new_value="JP",
        value_source="kb_wikidata",
        kb_rule="kb_org_high",
        snapshot_id=snap.snapshot_id,
        applied_at="2026-12-29T10:00:00+00:00",
    )
    con.commit()
    assert get_prev_values(con, ["a1", "a2"], "victim_country_iso") == {"a1": None, "a2": None}
    # a2 は人手で 'US' へ編集された → 楽観ロックがスキップする
    con.execute("UPDATE articles SET victim_country_iso = 'US' WHERE article_id = 'a2'")
    con.commit()
    rev = revert_consumer_rows(
        con, consumer="victim_country", since_iso="2026-12-29T00:00:00+00:00", apply=True
    )
    assert rev.reverted == 1 and rev.skipped_modified == 1
    assert con.execute(
        "SELECT victim_country_iso FROM articles WHERE article_id='a1'"
    ).fetchone() == (None,)
    assert con.execute(
        "SELECT victim_country_iso FROM articles WHERE article_id='a2'"
    ).fetchone() == ("US",)
