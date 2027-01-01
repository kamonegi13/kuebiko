"""Step R3 関門: SQLite→PostgreSQL 翻訳時の未エスケープ `%` 混入を防ぐ静的検査。

psycopg3 はパラメータ付きクエリ内の `%s` 等をプレースホルダとして解釈するため、
SQL 文字列リテラルに単一 `%` (例: `LIKE '%split%'`) を書くと SQLite 単体テストを全通過し、
本番 PostgreSQL でのみクラッシュする。`INSTR(col, 'lit') > 0` (→ `STRPOS`) または
バインド変数 `LIKE ?` を強制する。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from src.storage.db_backend import translate_sql

_REPO_ROOT = Path(__file__).resolve().parents[3]

# CREATE VIEW / DDL のみを含むスキーマ定義ファイル (パラメータ無し実行)
_DDL_ONLY_FILES: frozenset[str] = frozenset(
    {
        "src/storage/pg_schema.py",
        "src/storage/repo_base.py",
    }
)

# SQL 文字列中の `LIKE '%...'` / `LIKE '...%'` で `%%` にエスケープされていない単一 `%` を検出
_UNESCAPED_LIKE_PERCENT_RE = re.compile(
    r"\b(?:NOT\s+)?LIKE\s+'[^']*?(?<!%)%(?!%)[^']*?'",
    re.IGNORECASE,
)


def _iter_sql_string_literals(py_path: Path) -> list[tuple[int, str]]:
    """モジュール内の文字列リテラル (f-string 定数断片含む) を (lineno, text) で返す。"""
    tree = ast.parse(py_path.read_text(encoding="utf-8"))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append((getattr(node, "lineno", 0), node.value))
    return found


def test_no_unescaped_like_percent_literals_in_src() -> None:
    """src/ 内の実行 SQL に未エスケープ単一 `%` の LIKE リテラルが無いこと。"""
    violations: list[str] = []
    for p in sorted((_REPO_ROOT / "src").rglob("*.py")):
        rel = p.relative_to(_REPO_ROOT).as_posix()
        if rel in _DDL_ONLY_FILES:
            continue
        for lineno, literal in _iter_sql_string_literals(p):
            if "sqlite_master" in literal:
                continue
            m = _UNESCAPED_LIKE_PERCENT_RE.search(literal)
            if m is not None:
                violations.append(f"{rel}:{lineno}: {m.group(0)!r}")
    assert not violations, (
        "SQL 文字列リテラルに未エスケープの `%` を含む LIKE 句があります "
        "(PG で psycopg3 がプレースホルダと誤認してクラッシュします)。"
        "INSTR(col, 'lit') > 0 またはバインド変数 LIKE ? を使ってください:\n"
        + "\n".join(violations)
    )


def test_translate_sql_preserves_exact_placeholder_count() -> None:
    """translate_sql() 変換後の `%s` 数が元の `?` 数と一致し、INSTR が STRPOS へ翻訳されること。"""
    sql = (
        "SELECT id FROM event_items "
        "WHERE INSTR(LOWER(COALESCE(title, '')), 'split') > 0 "
        "AND last_reported_at >= ? AND origin = ?"
    )
    pg_sql = translate_sql(sql)
    assert "STRPOS(" in pg_sql
    assert pg_sql.count("%s") == sql.count("?") == 2
