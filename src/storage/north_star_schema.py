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
CREATE INDEX IF NOT EXISTS idx_articles_theatre ON articles(theatre);
ALTER TABLE event_items ADD COLUMN IF NOT EXISTS public_suppressed SMALLINT NOT NULL DEFAULT 0;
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
        conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_theatre ON articles(theatre)")

    ev_cols = {row["name"] for row in conn.execute("PRAGMA table_info(event_items)")}
    if ev_cols and "public_suppressed" not in ev_cols:
        conn.execute(
            "ALTER TABLE event_items ADD COLUMN public_suppressed INTEGER NOT NULL DEFAULT 0"
        )


__all__ = ["NORTH_STAR_PG_SCHEMA_SQL", "ensure_north_star_schema_sqlite"]
