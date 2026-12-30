"""prompt_budget_log テーブルおよび call_id 列移行の DDL モジュール (WF-1-01b)。

`pg_schema.py` / `schema_sql.py` の行数上限 (`test_size_ratchet.py`) を守りつつ、
PostgreSQL と SQLite の双方へ idempotent なスキーマと列移行を提供する。
"""

from __future__ import annotations

from typing import Any

_PROMPT_BUDGET_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_prompt_budget_log_ts_step
    ON prompt_budget_log (ts, step);
CREATE INDEX IF NOT EXISTS idx_prompt_budget_log_call_id
    ON prompt_budget_log (call_id);
"""

PROMPT_BUDGET_PG_SCHEMA_SQL = (
    """
-- WF-1-01b: プロンプト入力予算・出力上限到達の統一記録 (prompt_budget_log 1 行 : llm_usage 0..N 行)
CREATE TABLE IF NOT EXISTS prompt_budget_log (
    id              BIGSERIAL PRIMARY KEY,
    ts              TEXT NOT NULL,
    call_id         TEXT NOT NULL,
    step            TEXT NOT NULL,
    prompt_sha      TEXT NOT NULL DEFAULT '',
    prompt_ref      TEXT NOT NULL DEFAULT '',
    total_items     INTEGER,
    included_items  INTEGER,
    omitted_items   INTEGER,
    original_chars  INTEGER,
    emitted_chars   INTEGER,
    truncated_items INTEGER,
    hit_output_cap  SMALLINT NOT NULL DEFAULT 0,
    salvage_used    SMALLINT NOT NULL DEFAULT 0
);
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS call_id TEXT;
ALTER TABLE generation_inputs ADD COLUMN IF NOT EXISTS call_id TEXT;
"""
    + _PROMPT_BUDGET_INDEX_SQL
)

PROMPT_BUDGET_SQLITE_SCHEMA_SQL = (
    """
CREATE TABLE IF NOT EXISTS prompt_budget_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT NOT NULL,
    call_id         TEXT NOT NULL,
    step            TEXT NOT NULL,
    prompt_sha      TEXT NOT NULL DEFAULT '',
    prompt_ref      TEXT NOT NULL DEFAULT '',
    total_items     INTEGER,
    included_items  INTEGER,
    omitted_items   INTEGER,
    original_chars  INTEGER,
    emitted_chars   INTEGER,
    truncated_items INTEGER,
    hit_output_cap  INTEGER NOT NULL DEFAULT 0,
    salvage_used    INTEGER NOT NULL DEFAULT 0
);
"""
    + _PROMPT_BUDGET_INDEX_SQL
)


def ensure_prompt_budget_schema_sqlite(conn: Any) -> None:
    """SQLite へ prompt_budget_log 作成と llm_usage/generation_inputs の call_id 移行を行う。"""
    conn.executescript(PROMPT_BUDGET_SQLITE_SCHEMA_SQL)
    for table in ("llm_usage", "generation_inputs"):
        cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if cols and "call_id" not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN call_id TEXT")
