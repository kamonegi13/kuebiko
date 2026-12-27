"""データ層の整合性点検 (M10 移行5、DA-17・DA-18・DA-24・DA-08)。

すべての検査は SELECT のみ、PG では ``SET statement_timeout='20s'`` の下で実行する。
``detail`` には件数と先頭 5 件の ID (カンマ区切り文字列) のみを含める (本文・見出しを含めない)。
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from src.logging_config import get_logger
from src.ops.findings import Finding
from src.storage import db_backend
from src.storage.data_registry import DEFAULT_PATH as DEFAULT_REGISTRY_PATH
from src.storage.data_registry import load_data_registry
from src.storage.event_roots import item_roots
from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

_INTEGRITY_TIMEOUT = "20s"
_MERGE_LOOKBACK_DAYS = 30
_SAMPLE_IDS_LIMIT = 5
#: SQLite FTS5 が自動生成する内部補助テーブル接尾辞
_SQLITE_FTS_SUFFIXES = ("_data", "_idx", "_content", "_docsize", "_config")


def _sample_ids(ids: list[str]) -> str:
    return ",".join(ids[:_SAMPLE_IDS_LIMIT])


def _existing_tables(conn: Any, *, is_pg: bool) -> set[str]:
    if is_pg:
        rows = conn.execute("SELECT relname FROM pg_stat_user_tables").fetchall()
        return {str(r["relname"]) for r in rows}
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    out: set[str] = set()
    for r in rows:
        name = str(r["name"])
        if any(name.endswith(sfx) for sfx in _SQLITE_FTS_SUFFIXES):
            continue
        out.add(name)
    return out


def _check_registry_tables(
    conn: Any,
    *,
    is_pg: bool,
    today: date,
    registry_path: Path,
) -> list[Finding]:
    tables, backups = load_data_registry(registry_path)
    existing = _existing_tables(conn, is_pg=is_pg)
    findings: list[Finding] = []

    unregistered = sorted(t for t in existing if t not in tables and t not in backups)
    if unregistered:
        findings.append(
            Finding(
                key="data.unregistered_table",
                severity="warn",
                title=f"台帳に未登録の表が {len(unregistered)} 件あります",
                detail={"count": len(unregistered), "ids": _sample_ids(unregistered)},
            )
        )

    expired = sorted(name for name, exp in backups.items() if exp < today and name in existing)
    if expired:
        findings.append(
            Finding(
                key="data.backup_table_expired",
                severity="info",
                title=f"保持期限を過ぎた退避表が {len(expired)} 件残っています",
                detail={"count": len(expired), "ids": _sample_ids(expired)},
            )
        )
    return findings


def _check_event_items_without_members(conn: Any) -> Finding | None:
    rows = conn.execute(
        """
        SELECT i.id
          FROM event_items i
         WHERE i.merged_into IS NULL
           AND NOT EXISTS (
               SELECT 1 FROM event_item_members m WHERE m.item_id = i.id
           )
         ORDER BY i.id
        """
    ).fetchall()
    ids = [str(r["id"]) for r in rows]
    if not ids:
        return None
    return Finding(
        key="data.event_item_without_members",
        severity="warn",
        title=f"メンバー記事が 0 件の生きた事象が {len(ids)} 件あります",
        detail={"count": len(ids), "ids": _sample_ids(ids)},
    )


def _check_merge_not_applied(conn: Any, *, now: datetime) -> Finding | None:
    cutoff = (now.astimezone(UTC) - timedelta(days=_MERGE_LOOKBACK_DAYS)).isoformat()
    rows = conn.execute(
        """
        SELECT target_id, absorbed_id
          FROM event_merge_decisions
         WHERE decided_at >= ?
           AND (undone_at IS NULL OR undone_at = '')
         ORDER BY id DESC
        """,
        (cutoff,),
    ).fetchall()
    if not rows:
        return None
    pairs = [(str(r["target_id"]), str(r["absorbed_id"])) for r in rows]
    all_ids = [item_id for pair in pairs for item_id in pair]
    roots = item_roots(conn, all_ids)
    mismatched: list[str] = []
    seen: set[str] = set()
    for target_id, absorbed_id in pairs:
        if (
            roots.get(target_id, target_id) != roots.get(absorbed_id, absorbed_id)
            and absorbed_id not in seen
        ):
            seen.add(absorbed_id)
            mismatched.append(absorbed_id)
    if not mismatched:
        return None
    return Finding(
        key="data.merge_not_applied",
        severity="warn",
        title=f"未撤回の統合決定と事象の根が食い違う件が {len(mismatched)} 件あります",
        detail={"count": len(mismatched), "ids": _sample_ids(mismatched)},
    )


def _check_event_importance_empty(conn: Any) -> Finding | None:
    rows = conn.execute(
        """
        SELECT id
          FROM event_items
         WHERE merged_into IS NULL
           AND COALESCE(importance, '') = ''
         ORDER BY id
        """
    ).fetchall()
    ids = [str(r["id"]) for r in rows]
    if not ids:
        return None
    return Finding(
        key="data.event_importance_empty",
        severity="warn",
        title=f"重要度が空の生きた事象が {len(ids)} 件あります",
        detail={"count": len(ids), "ids": _sample_ids(ids)},
    )


def _check_orphan_rows(conn: Any) -> Finding | None:
    queries: tuple[tuple[str, str], ...] = (
        (
            "members_no_item",
            """
            SELECT m.item_id AS oid
              FROM event_item_members m
             WHERE NOT EXISTS (SELECT 1 FROM event_items i WHERE i.id = m.item_id)
             ORDER BY m.item_id
            """,
        ),
        (
            "members_no_article",
            """
            SELECT m.article_id AS oid
              FROM event_item_members m
             WHERE NOT EXISTS (SELECT 1 FROM articles a WHERE a.article_id = m.article_id)
             ORDER BY m.article_id
            """,
        ),
        (
            "entities_no_article",
            """
            SELECT e.article_id AS oid
              FROM article_entities e
             WHERE NOT EXISTS (SELECT 1 FROM articles a WHERE a.article_id = e.article_id)
             ORDER BY e.article_id
            """,
        ),
        (
            "evidence_no_situation",
            """
            SELECT e.situation_id AS oid
              FROM situation_evidence e
             WHERE NOT EXISTS (SELECT 1 FROM situations s WHERE s.situation_id = e.situation_id)
             ORDER BY e.situation_id
            """,
        ),
    )
    total = 0
    sample: list[str] = []
    for label, sql in queries:
        rows = conn.execute(sql).fetchall()
        total += len(rows)
        for r in rows:
            if len(sample) < _SAMPLE_IDS_LIMIT:
                sample.append(f"{label}:{r['oid']}")
    if total == 0:
        return None
    return Finding(
        key="data.orphan_rows",
        severity="warn",
        title=f"参照先の無い孤児行が {total} 件あります",
        detail={"count": total, "ids": _sample_ids(sample)},
    )


def _run_checks(
    conn: Any,
    *,
    now: datetime,
    is_pg: bool,
    registry_path: Path,
) -> list[Finding]:
    findings: list[Finding] = []
    findings.extend(
        _check_registry_tables(
            conn,
            is_pg=is_pg,
            today=now.astimezone(UTC).date(),
            registry_path=registry_path,
        )
    )
    for maybe in (
        _check_event_items_without_members(conn),
        _check_merge_not_applied(conn, now=now),
        _check_event_importance_empty(conn),
        _check_orphan_rows(conn),
    ):
        if maybe is not None:
            findings.append(maybe)
    return findings


def check_data_integrity(
    repo: RunHistoryRepository,
    now: datetime,
    *,
    registry_path: Path = DEFAULT_REGISTRY_PATH,
) -> list[Finding] | None:
    """データ層の整合性を検査し所見を返す (確かめられなければ ``None``)。"""
    is_pg = db_backend.is_pg_enabled()
    try:
        with repo._connect() as conn:  # noqa: SLF001
            if is_pg:
                with db_backend.atomic(conn):
                    conn.execute(f"SET LOCAL statement_timeout = '{_INTEGRITY_TIMEOUT}'")
                    return _run_checks(conn, now=now, is_pg=True, registry_path=registry_path)
            return _run_checks(conn, now=now, is_pg=False, registry_path=registry_path)
    except Exception as exc:  # noqa: BLE001 — 確かめられない場合は None で既存所見を維持
        _log.warning("data_integrity_check_failed", error=type(exc).__name__)
        return None


__all__ = ["check_data_integrity"]
