"""P4-06a: Geocoder の local_kb (kb_entities / kb_aliases) 優先読取とフォールバックテスト。"""

from __future__ import annotations

import sqlite3

from src.cti.geocoder import Geocoder, GeoPrecision
from src.storage.kb_schema import GEO_SQLITE_SCHEMA_SQL, KB_SQLITE_SCHEMA_SQL


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(GEO_SQLITE_SCHEMA_SQL)
    con.executescript(KB_SQLITE_SCHEMA_SQL)
    con.execute(
        "CREATE TABLE geo_orgs (name_lower TEXT PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL)"
    )
    return con


def test_org_prefers_local_kb_over_legacy_geo_orgs() -> None:
    con = _conn()
    con.execute("INSERT INTO geo_orgs VALUES ('acme', 10.0, 20.0)")
    con.execute(
        "INSERT INTO kb_entities (entity_id, cluster_id, entity_kind, canonical_name, "
        "country_iso, hq_lat, hq_lon, source, source_priority, updated_at) "
        "VALUES ('wd:Q1', 'c1', 'organization', 'Acme Corp', 'JP', 35.68, 139.76, "
        "'wikidata', 10, '2026-12-31T00:00:00Z')"
    )
    con.execute(
        "INSERT INTO kb_aliases "
        "(norm_key, entity_id, alias_raw, alias_kind, lang, source_priority) "
        "VALUES ('acme', 'wd:Q1', 'Acme', 'canonical', 'en', 10)"
    )

    pt = Geocoder().org(con, "Acme")
    assert pt is not None
    assert pt.precision is GeoPrecision.ORG_HQ
    assert pt.source == "local_kb"
    assert (pt.lat, pt.lon) == (35.68, 139.76)


def test_org_falls_back_to_geo_orgs_when_kb_absent() -> None:
    con = _conn()
    con.execute("INSERT INTO geo_orgs VALUES ('legacyorg', 40.71, -74.00)")

    pt = Geocoder().org(con, "LegacyOrg")
    assert pt is not None
    assert pt.source == "wikidata"
    assert (pt.lat, pt.lon) == (40.71, -74.00)


def test_city_and_admin1_prefer_local_kb_when_present() -> None:
    con = _conn()
    con.execute(
        "INSERT INTO kb_entities (entity_id, cluster_id, entity_kind, canonical_name, "
        "country_iso, hq_lat, hq_lon, source, source_priority, updated_at) VALUES "
        "('kb:city:osaka', 'c2', 'city', 'Osaka', 'JP', "
        "34.69, 135.50, 'geonames', 10, '2026-12-31'),"
        "('kb:adm1:osaka', 'c3', 'admin1', 'Osaka', 'JP', "
        "34.68, 135.52, 'geonames', 10, '2026-12-31')"
    )
    con.execute(
        "INSERT INTO kb_aliases "
        "(norm_key, entity_id, alias_raw, alias_kind, lang, source_priority) VALUES "
        "('osaka', 'kb:city:osaka', 'Osaka', 'canonical', 'en', 10),"
        "('osaka', 'kb:adm1:osaka', 'Osaka', 'canonical', 'en', 10)"
    )
    g = Geocoder()
    c = g.city(con, "Osaka", "JP")
    a = g.admin1(con, "大阪府", "JP")
    assert c is not None and c.source == "local_kb" and (c.lat, c.lon) == (34.69, 135.50)
    assert a is not None and a.source == "local_kb" and (a.lat, a.lon) == (34.68, 135.52)
