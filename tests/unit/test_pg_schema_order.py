"""PG スキーマ文の順序の不変条件。

空の PG へ一括で流すと、CREATE TABLE より前の ALTER TABLE / CREATE INDEX は
UndefinedTable で落ちる。既存 DB では通るため気付きにくい (PG-SCHEMA-ORDER)。
"""

from __future__ import annotations

import re

from src.storage.pg_schema import get_schema_sql

_CREATE_RE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", re.I)
_ALTER_RE = re.compile(r"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?(\w+)", re.I)
_INDEX_RE = re.compile(
    r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?\w+\s+ON\s+(\w+)", re.I
)


def _strip_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _violations() -> list[str]:
    created: set[str] = set()
    bad: list[str] = []
    for stmt in _strip_comments(get_schema_sql()).split(";"):
        text = " ".join(stmt.split())
        if not text:
            continue
        match = _CREATE_RE.match(text)
        if match:
            created.add(match.group(1).lower())
            continue
        dep = _ALTER_RE.match(text) or _INDEX_RE.match(text)
        if dep and dep.group(1).lower() not in created:
            bad.append(text[:100])
    return bad


def test_alter_and_index_come_after_their_create_table() -> None:
    assert _violations() == []


def test_schema_has_statements_to_check() -> None:
    sql = _strip_comments(get_schema_sql())
    assert len(_CREATE_RE.findall(sql)) > 50
    assert len(_ALTER_RE.findall(sql)) > 50
