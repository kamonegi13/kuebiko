"""North Star Phase 1 安全契約用の追加列 DDL (SQLite / PostgreSQL 共通、冪等)。

``repo_base.py`` / ``pg_schema.py`` の肥大化を避けるため ``prompt_budget_schema.py`` と
同型で分離する:

- ``articles.public_suppressed`` / ``articles.public_suppressed_reason`` (Phase 1-04 緊急パージ)
- ``articles.overload_recheck_pending`` (Phase 1-08 過負荷縮退時の要再判定)
- ``event_items.public_suppressed`` (Phase 1-04 事象単位緊急パージ)
"""

from __future__ import annotations

import sqlite3
from typing import Final

NORTH_STAR_PG_SCHEMA_SQL: Final[str] = """
-- Phase 1-04 / 1-08: 公開面緊急パージ列・過負荷再判定列 (idempotent)
ALTER TABLE articles ADD COLUMN IF NOT EXISTS public_suppressed SMALLINT NOT NULL DEFAULT 0;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS public_suppressed_reason TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS overload_recheck_pending SMALLINT NOT NULL DEFAULT 0;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS subject_country_iso TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS theatre TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS lanes_json TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS victim_record_checked_at TEXT NOT NULL DEFAULT '';
ALTER TABLE articles ADD COLUMN IF NOT EXISTS victim_record_model TEXT NOT NULL DEFAULT '';
ALTER TABLE articles ADD COLUMN IF NOT EXISTS victim_record_attempts INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_articles_theatre ON articles(theatre);
ALTER TABLE event_items ADD COLUMN IF NOT EXISTS public_suppressed SMALLINT NOT NULL DEFAULT 0;
ALTER TABLE ops_notices ADD COLUMN IF NOT EXISTS expired_at TEXT NOT NULL DEFAULT '';

-- Phase 1-02: L2 同一性永続キャッシュ 2 表 (組織名寄せ / 記事ペア)
CREATE TABLE IF NOT EXISTS org_identity_cache (
    norm_a          TEXT NOT NULL,
    norm_b          TEXT NOT NULL,
    kb_snapshot_id  TEXT NOT NULL,
    judge_version   TEXT NOT NULL,
    verdict         TEXT NOT NULL,
    score           DOUBLE PRECISION,
    source          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (norm_a, norm_b, kb_snapshot_id, judge_version)
);
CREATE INDEX IF NOT EXISTS idx_org_id_cache_created ON org_identity_cache(created_at);

CREATE TABLE IF NOT EXISTS event_pair_cache (
    article_a       TEXT NOT NULL,
    article_b       TEXT NOT NULL,
    input_sha       TEXT NOT NULL,
    judge_version   TEXT NOT NULL,
    p_same          DOUBLE PRECISION NOT NULL,
    p_contain       DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    verdict         TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (article_a, article_b, input_sha, judge_version)
);
CREATE INDEX IF NOT EXISTS idx_event_pair_cache_created ON event_pair_cache(created_at);

-- Phase 1-12a: L1 被害組織正規化レコード (article_victims)
CREATE TABLE IF NOT EXISTS article_victims (
    article_id         TEXT NOT NULL,
    row_idx            INTEGER NOT NULL,
    name               TEXT NOT NULL,
    role               TEXT NOT NULL,
    impact             TEXT NOT NULL,
    confirmation       TEXT NOT NULL,
    count_expr         TEXT,
    count_scope        TEXT NOT NULL,
    size               TEXT NOT NULL,
    access_confirmed   SMALLINT NOT NULL DEFAULT 0,
    country_llm        TEXT,
    country_resolved   TEXT,
    sector_llm         TEXT,
    sector_resolved    TEXT,
    kb_entity_id       TEXT,
    is_critical_infra  SMALLINT NOT NULL DEFAULT 0,
    resolution_source  TEXT NOT NULL,
    created_at         TEXT NOT NULL,
    PRIMARY KEY (article_id, row_idx)
);
CREATE INDEX IF NOT EXISTS idx_article_victims_role ON article_victims(article_id, role);
CREATE INDEX IF NOT EXISTS idx_article_victims_kb ON article_victims(kb_entity_id);
CREATE INDEX IF NOT EXISTS idx_article_victims_country_conf
    ON article_victims(country_resolved, confirmation);

-- Step B4 (3A): EXPLAIN 実証済の厳選 4 索引 (size_ratchet 維持のためここに集約)
CREATE INDEX IF NOT EXISTS idx_summary_embeddings_created_at ON summary_embeddings(created_at);
CREATE INDEX IF NOT EXISTS idx_job_run_log_ran_at ON job_run_log(ran_at);
CREATE INDEX IF NOT EXISTS idx_shadow_events_ts ON shadow_events(ts);
CREATE INDEX IF NOT EXISTS idx_event_draft_rejects_created_at ON event_draft_rejects(created_at);

-- Step C (4B / H13): 軽量 FIRST EPSS (履歴表なし、DB 出現 CVE + ウォッチリストのみ保持)
CREATE TABLE IF NOT EXISTS cve_epss (
    cve_id        TEXT PRIMARY KEY,
    epss          DOUBLE PRECISION NOT NULL,
    percentile    DOUBLE PRECISION NOT NULL,
    epss_7d_ago   DOUBLE PRECISION,
    model_version TEXT NOT NULL DEFAULT '',
    updated_at    TEXT NOT NULL
);
"""


def ensure_north_star_schema_sqlite(conn: sqlite3.Connection) -> None:
    """SQLite の既存 DB に対して Phase 1 安全契約列を冪等追加する。"""
    art_cols = {row["name"] for row in conn.execute("PRAGMA table_info(articles)")}
    if art_cols:
        if "public_suppressed" not in art_cols:
            conn.execute(
                "ALTER TABLE articles ADD COLUMN public_suppressed INTEGER NOT NULL DEFAULT 0"
            )
        if "public_suppressed_reason" not in art_cols:
            conn.execute("ALTER TABLE articles ADD COLUMN public_suppressed_reason TEXT")
        if "overload_recheck_pending" not in art_cols:
            conn.execute(
                "ALTER TABLE articles "
                "ADD COLUMN overload_recheck_pending INTEGER NOT NULL DEFAULT 0"
            )
        if "subject_country_iso" not in art_cols:
            conn.execute("ALTER TABLE articles ADD COLUMN subject_country_iso TEXT")
        if "theatre" not in art_cols:
            conn.execute("ALTER TABLE articles ADD COLUMN theatre TEXT")
        if "lanes_json" not in art_cols:
            conn.execute("ALTER TABLE articles ADD COLUMN lanes_json TEXT")
        if "victim_record_checked_at" not in art_cols:
            conn.execute(
                "ALTER TABLE articles ADD COLUMN victim_record_checked_at TEXT NOT NULL DEFAULT ''"
            )
        if "victim_record_model" not in art_cols:
            conn.execute(
                "ALTER TABLE articles ADD COLUMN victim_record_model TEXT NOT NULL DEFAULT ''"
            )
        if "victim_record_attempts" not in art_cols:
            conn.execute(
                "ALTER TABLE articles ADD COLUMN victim_record_attempts INTEGER NOT NULL DEFAULT 0"
            )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_theatre ON articles(theatre)")

    ev_cols = {row["name"] for row in conn.execute("PRAGMA table_info(event_items)")}
    if ev_cols and "public_suppressed" not in ev_cols:
        conn.execute(
            "ALTER TABLE event_items ADD COLUMN public_suppressed INTEGER NOT NULL DEFAULT 0"
        )

    notice_cols = {row["name"] for row in conn.execute("PRAGMA table_info(ops_notices)")}
    if notice_cols and "expired_at" not in notice_cols:
        conn.execute("ALTER TABLE ops_notices ADD COLUMN expired_at TEXT NOT NULL DEFAULT ''")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS org_identity_cache (
            norm_a          TEXT NOT NULL,
            norm_b          TEXT NOT NULL,
            kb_snapshot_id  TEXT NOT NULL,
            judge_version   TEXT NOT NULL,
            verdict         TEXT NOT NULL,
            score           REAL,
            source          TEXT NOT NULL,
            created_at      TEXT NOT NULL,
            PRIMARY KEY (norm_a, norm_b, kb_snapshot_id, judge_version)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_org_id_cache_created ON org_identity_cache(created_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS event_pair_cache (
            article_a       TEXT NOT NULL,
            article_b       TEXT NOT NULL,
            input_sha       TEXT NOT NULL,
            judge_version   TEXT NOT NULL,
            p_same          REAL NOT NULL,
            p_contain       REAL NOT NULL DEFAULT 0.0,
            verdict         TEXT NOT NULL,
            created_at      TEXT NOT NULL,
            PRIMARY KEY (article_a, article_b, input_sha, judge_version)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_event_pair_cache_created ON event_pair_cache(created_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS article_victims (
            article_id         TEXT NOT NULL,
            row_idx            INTEGER NOT NULL,
            name               TEXT NOT NULL,
            role               TEXT NOT NULL,
            impact             TEXT NOT NULL,
            confirmation       TEXT NOT NULL,
            count_expr         TEXT,
            count_scope        TEXT NOT NULL,
            size               TEXT NOT NULL,
            access_confirmed   INTEGER NOT NULL DEFAULT 0,
            country_llm        TEXT,
            country_resolved   TEXT,
            sector_llm         TEXT,
            sector_resolved    TEXT,
            kb_entity_id       TEXT,
            is_critical_infra  INTEGER NOT NULL DEFAULT 0,
            resolution_source  TEXT NOT NULL,
            created_at         TEXT NOT NULL,
            PRIMARY KEY (article_id, row_idx)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_article_victims_role ON article_victims(article_id, role)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_article_victims_kb ON article_victims(kb_entity_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_article_victims_country_conf"
        " ON article_victims(country_resolved, confirmation)"
    )
    existing_tables = {
        str(r["name"]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    for tbl, idx_sql in (
        (
            "summary_embeddings",
            "CREATE INDEX IF NOT EXISTS idx_summary_embeddings_created_at"
            " ON summary_embeddings(created_at)",
        ),
        (
            "job_run_log",
            "CREATE INDEX IF NOT EXISTS idx_job_run_log_ran_at ON job_run_log(ran_at)",
        ),
        (
            "shadow_events",
            "CREATE INDEX IF NOT EXISTS idx_shadow_events_ts ON shadow_events(ts)",
        ),
        (
            "event_draft_rejects",
            "CREATE INDEX IF NOT EXISTS idx_event_draft_rejects_created_at"
            " ON event_draft_rejects(created_at)",
        ),
    ):
        if tbl in existing_tables:
            conn.execute(idx_sql)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cve_epss (
            cve_id        TEXT PRIMARY KEY,
            epss          REAL NOT NULL,
            percentile    REAL NOT NULL,
            epss_7d_ago   REAL,
            model_version TEXT NOT NULL DEFAULT '',
            updated_at    TEXT NOT NULL
        )
        """
    )


__all__ = ["NORTH_STAR_PG_SCHEMA_SQL", "ensure_north_star_schema_sqlite"]
