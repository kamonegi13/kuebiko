"""GeoNames gazetteer およびローカル KB 向け DDL モジュール (KB-0-05 / KB-1-01)。

`pg_schema.py` / `schema_sql.py` の行数上限 (test_size_ratchet) を保ちながら、
PG / SQLite 双方の idempotent DDL を対称管理する。
"""

from __future__ import annotations

from typing import Any

GEO_PG_SCHEMA_SQL = """
-- KB-0-05 (G-09): GeoNames gazetteer の DDL と name_lower 逆引き索引を正式登録
CREATE TABLE IF NOT EXISTS geo_cities (
    country_code TEXT NOT NULL,
    name_lower   TEXT NOT NULL,
    lat          DOUBLE PRECISION NOT NULL,
    lon          DOUBLE PRECISION NOT NULL,
    population   BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (country_code, name_lower)
);
CREATE INDEX IF NOT EXISTS idx_geo_cities_name_lower
    ON geo_cities(name_lower);

CREATE TABLE IF NOT EXISTS geo_admin1 (
    country_code TEXT NOT NULL,
    name_lower   TEXT NOT NULL,
    admin1_code  TEXT NOT NULL,
    lat          DOUBLE PRECISION NOT NULL,
    lon          DOUBLE PRECISION NOT NULL,
    population   BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (country_code, name_lower)
);
CREATE INDEX IF NOT EXISTS idx_geo_admin1_name_lower
    ON geo_admin1(name_lower);
"""

GEO_SQLITE_SCHEMA_SQL = """
-- KB-0-05 (G-09): GeoNames gazetteer の DDL と name_lower 逆引き索引を正式登録
CREATE TABLE IF NOT EXISTS geo_cities (
    country_code TEXT NOT NULL,
    name_lower   TEXT NOT NULL,
    lat          REAL NOT NULL,
    lon          REAL NOT NULL,
    population   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (country_code, name_lower)
);
CREATE INDEX IF NOT EXISTS idx_geo_cities_name_lower
    ON geo_cities(name_lower);

CREATE TABLE IF NOT EXISTS geo_admin1 (
    country_code TEXT NOT NULL,
    name_lower   TEXT NOT NULL,
    admin1_code  TEXT NOT NULL,
    lat          REAL NOT NULL,
    lon          REAL NOT NULL,
    population   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (country_code, name_lower)
);
CREATE INDEX IF NOT EXISTS idx_geo_admin1_name_lower
    ON geo_admin1(name_lower);
"""

_KB_COMMON_TABLES_SQL = """
-- KB-1-01: ローカル KB (Tier B Hot PG / SQLite テスト共通スキーマ)
CREATE TABLE IF NOT EXISTS kb_entities (
    entity_id         TEXT PRIMARY KEY,
    cluster_id        TEXT NOT NULL,
    entity_kind       TEXT NOT NULL,
    canonical_name    TEXT NOT NULL,
    canonical_name_ja TEXT,
    canonical_name_en TEXT,
    country_iso       TEXT,
    sector_canonical  TEXT,
    nta_corp_number   TEXT,
    hq_lat            DOUBLE PRECISION,
    hq_lon            DOUBLE PRECISION,
    cve_count         INTEGER NOT NULL DEFAULT 0,
    source            TEXT NOT NULL,
    source_priority   INTEGER NOT NULL,
    external_ref      TEXT,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kb_entities_cluster
    ON kb_entities(cluster_id);
CREATE INDEX IF NOT EXISTS idx_kb_entities_kind_country
    ON kb_entities(entity_kind, country_iso);
CREATE INDEX IF NOT EXISTS idx_kb_entities_nta
    ON kb_entities(nta_corp_number) WHERE nta_corp_number IS NOT NULL;

CREATE TABLE IF NOT EXISTS kb_aliases (
    norm_key        TEXT NOT NULL,
    entity_id       TEXT NOT NULL,
    alias_raw       TEXT NOT NULL,
    alias_kind      TEXT NOT NULL,
    lang            TEXT NOT NULL DEFAULT '',
    source_priority INTEGER NOT NULL,
    PRIMARY KEY (norm_key, entity_id, alias_raw)
);
CREATE INDEX IF NOT EXISTS idx_kb_aliases_entity
    ON kb_aliases(entity_id);

CREATE TABLE IF NOT EXISTS kb_entity_domains (
    entity_id      TEXT NOT NULL,
    full_host      TEXT NOT NULL,
    reg_domain     TEXT NOT NULL,
    is_shared_host INTEGER NOT NULL DEFAULT 0,
    source         TEXT NOT NULL,
    PRIMARY KEY (entity_id, full_host)
);
CREATE INDEX IF NOT EXISTS idx_kb_domains_full_host
    ON kb_entity_domains(full_host) WHERE is_shared_host = 0;
CREATE INDEX IF NOT EXISTS idx_kb_domains_reg_domain
    ON kb_entity_domains(reg_domain) WHERE is_shared_host = 0;

CREATE TABLE IF NOT EXISTS kb_relations (
    src_entity_id TEXT NOT NULL,
    rel_type      TEXT NOT NULL,
    dst_entity_id TEXT NOT NULL,
    source        TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (src_entity_id, rel_type, dst_entity_id)
);
CREATE INDEX IF NOT EXISTS idx_kb_relations_dst
    ON kb_relations(dst_entity_id, rel_type);

CREATE TABLE IF NOT EXISTS kb_meta (
    source            TEXT PRIMARY KEY,
    version_tag       TEXT NOT NULL,
    norm_version      TEXT NOT NULL,
    row_count         INTEGER NOT NULL,
    group_counts_json TEXT NOT NULL DEFAULT '{}',
    ingested_at       TEXT NOT NULL,
    license           TEXT NOT NULL,
    notes             TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS kb_snapshots (
    snapshot_id     TEXT PRIMARY KEY,
    combined_sha256 TEXT NOT NULL,
    norm_version    TEXT NOT NULL,
    sources_json    TEXT NOT NULL,
    archive_path    TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);
"""

_PROVENANCE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_article_kb_prov_article
    ON article_kb_provenance(article_id, field);
CREATE INDEX IF NOT EXISTS idx_article_kb_prov_consumer_time
    ON article_kb_provenance(consumer, applied_at);
"""

KB_PG_SCHEMA_SQL = (
    GEO_PG_SCHEMA_SQL
    + _KB_COMMON_TABLES_SQL
    + """
CREATE TABLE IF NOT EXISTS article_kb_provenance (
    id           BIGSERIAL PRIMARY KEY,
    article_id   TEXT NOT NULL,
    consumer     TEXT NOT NULL,
    field        TEXT NOT NULL,
    prev_value   TEXT,
    new_value    TEXT NOT NULL,
    value_source TEXT NOT NULL,
    kb_rule      TEXT NOT NULL,
    snapshot_id  TEXT NOT NULL,
    applied_at   TEXT NOT NULL,
    reverted_at  TEXT
);
"""
    + _PROVENANCE_INDEX_SQL
)

KB_SQLITE_SCHEMA_SQL = (
    GEO_SQLITE_SCHEMA_SQL
    + _KB_COMMON_TABLES_SQL.replace("DOUBLE PRECISION", "REAL")
    + """
CREATE TABLE IF NOT EXISTS article_kb_provenance (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id   TEXT NOT NULL,
    consumer     TEXT NOT NULL,
    field        TEXT NOT NULL,
    prev_value   TEXT,
    new_value    TEXT NOT NULL,
    value_source TEXT NOT NULL,
    kb_rule      TEXT NOT NULL,
    snapshot_id  TEXT NOT NULL,
    applied_at   TEXT NOT NULL,
    reverted_at  TEXT
);
"""
    + _PROVENANCE_INDEX_SQL
)


def ensure_kb_schema(con: Any, *, dialect: str = "sqlite") -> None:
    """PG / SQLite 接続へ KB テーブル群を idempotent に作成する (KB-1-01)。"""
    sql = KB_PG_SCHEMA_SQL if dialect == "postgres" else KB_SQLITE_SCHEMA_SQL
    if dialect == "sqlite" and hasattr(con, "executescript"):
        con.executescript(sql)
        return
    for raw_stmt in sql.split(";"):
        stmt = "\n".join(
            ln for ln in raw_stmt.splitlines() if ln.strip() and not ln.strip().startswith("--")
        ).strip()
        if stmt:
            con.execute(stmt)
    if hasattr(con, "commit"):
        con.commit()
