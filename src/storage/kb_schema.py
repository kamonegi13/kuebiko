"""GeoNames gazetteer およびローカル KB 向け DDL モジュール (KB-0-05 / KB-1-01)。

`pg_schema.py` / `schema_sql.py` の行数上限 (test_size_ratchet) を保ちながら、
PG / SQLite 双方の idempotent DDL を対称管理する。
"""

from __future__ import annotations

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
