"""データ台帳 (config/data_registry.yaml) に基づく共通バッチ purge (M10 移行3)。

対象は ``retention.purge == "registry"`` かつ ``retention.days is not None`` の全表。
表名・列名は厳格な正規表現で検査し、バッチ単位のトランザクションでロック競合を抑えて削除する。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.logging_config import get_logger
from src.storage import db_backend
from src.storage.data_registry import TableEntry
from src.storage.records import DEFAULT_DB_PATH

_log = get_logger(__name__)

PURGE_BATCH = 5000
PURGE_MAX_BATCHES = 200
PURGE_STATEMENT_TIMEOUT = "30s"
PURGE_LOCK_TIMEOUT = "3s"

_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
#: YYYY-MM-DD の日付文字列で保持期限を比較する表 (repo_event_edge_records._cutoff_date と一致)
_DATE_ONLY_TABLES: frozenset[str] = frozenset({"event_edge_records"})


@dataclass(frozen=True)
class PurgeOutcome:
    """台帳 purge 1 回の結果。表ごとの削除件数・上限到達表・失敗表を保持する。"""

    deleted: dict[str, int] = field(default_factory=dict)
    backlog: tuple[str, ...] = ()
    failed: dict[str, str] = field(default_factory=dict)


def _validate_identifier(name: str, *, kind: str) -> str:
    if not _IDENT_RE.fullmatch(name):
        raise ValueError(f"不正な {kind} 識別子です: {name!r}")
    return name


def cutoff_for_entry(entry: TableEntry, now: datetime) -> str:
    """台帳エントリの保持日数から切り捨て基準文字列を算出する。"""
    days = entry.retention.days
    if days is None:
        raise ValueError(f"{entry.name}: retention.days が null です")
    target = now.astimezone(UTC) - timedelta(days=days)
    if entry.name in _DATE_ONLY_TABLES:
        return target.date().isoformat()
    return target.isoformat()


def _registry_targets(entries: Mapping[str, TableEntry]) -> list[tuple[TableEntry, str, str]]:
    """purge 対象を抽出し、実行前に全表名・列名を検査する。"""
    targets: list[tuple[TableEntry, str, str]] = []
    for key, entry in sorted(entries.items()):
        if entry.retention.purge != "registry" or entry.retention.days is None:
            continue
        table = _validate_identifier(entry.name or key, kind="table")
        col_raw = entry.retention.column or ""
        col = _validate_identifier(col_raw, kind="column")
        targets.append((entry, table, col))
    return targets


def _purge_one_table(
    conn: object,
    *,
    table: str,
    column: str,
    cutoff: str,
    is_pg: bool,
    batch_size: int,
    max_batches: int,
) -> tuple[int, bool]:
    """1 表をバッチ単位のトランザクションで削除する。戻り値: (削除合計, 上限到達か)。"""
    row_key = "ctid" if is_pg else "rowid"
    sql = (
        f"DELETE FROM {table} WHERE {row_key} IN "
        f"(SELECT {row_key} FROM {table} WHERE {column} < ? LIMIT ?)"
    )  # noqa: S608 — table/column は _IDENT_RE 検査済み
    total = 0
    hit_cap = False
    for _ in range(max_batches):
        with db_backend.atomic(conn):
            if is_pg:
                conn.execute(f"SET LOCAL statement_timeout = '{PURGE_STATEMENT_TIMEOUT}'")  # type: ignore[attr-defined]
                conn.execute(f"SET LOCAL lock_timeout = '{PURGE_LOCK_TIMEOUT}'")  # type: ignore[attr-defined]
            cur = conn.execute(sql, (cutoff, batch_size))  # type: ignore[attr-defined]
            deleted = int(cur.rowcount or 0)
        total += deleted
        if deleted < batch_size:
            return total, False
        hit_cap = True
    return total, hit_cap


def purge_by_registry_detailed(
    entries: Mapping[str, TableEntry],
    *,
    now: datetime,
    db_path: Path = DEFAULT_DB_PATH,
    batch_size: int = PURGE_BATCH,
    max_batches: int = PURGE_MAX_BATCHES,
) -> PurgeOutcome:
    """台帳の ``purge: registry`` 表をすべて削除し、詳細結果 (件数・上限・失敗) を返す。"""
    targets = _registry_targets(entries)
    if not targets:
        return PurgeOutcome()

    is_pg = db_backend.is_pg_enabled()
    deleted_map: dict[str, int] = {}
    backlog: list[str] = []
    failed: dict[str, str] = {}

    conn = db_backend.connect(db_path)
    try:
        for entry, table, column in targets:
            cutoff = cutoff_for_entry(entry, now)
            try:
                count, hit_cap = _purge_one_table(
                    conn,
                    table=table,
                    column=column,
                    cutoff=cutoff,
                    is_pg=is_pg,
                    batch_size=batch_size,
                    max_batches=max_batches,
                )
                deleted_map[table] = count
                if hit_cap:
                    backlog.append(table)
                    _log.warning(
                        "registry_purge_backlog",
                        table=table,
                        deleted=count,
                        max_batches=max_batches,
                    )
            except Exception as exc:  # noqa: BLE001 — 1 表の失敗で残りを止めない
                failed[table] = f"{type(exc).__name__}: {exc}"
                deleted_map[table] = 0
                _log.error("registry_purge_failed", table=table, error=str(exc))
    finally:
        conn.close()

    return PurgeOutcome(deleted=deleted_map, backlog=tuple(backlog), failed=failed)


def purge_by_registry(
    entries: Mapping[str, TableEntry],
    *,
    now: datetime,
    db_path: Path = DEFAULT_DB_PATH,
    batch_size: int = PURGE_BATCH,
    max_batches: int = PURGE_MAX_BATCHES,
) -> dict[str, int]:
    """台帳の ``purge: registry`` 表をすべて削除し、表ごとの削除件数を返す。"""
    return purge_by_registry_detailed(
        entries,
        now=now,
        db_path=db_path,
        batch_size=batch_size,
        max_batches=max_batches,
    ).deleted


__all__ = [
    "PURGE_BATCH",
    "PURGE_LOCK_TIMEOUT",
    "PURGE_MAX_BATCHES",
    "PURGE_STATEMENT_TIMEOUT",
    "PurgeOutcome",
    "cutoff_for_entry",
    "purge_by_registry",
    "purge_by_registry_detailed",
]
