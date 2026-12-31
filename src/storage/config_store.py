"""運用 config の DB バックエンド store。

routing rules / source_quality / PIR 等、**運用中に UI から編集し履歴が要る config** を
DB (``app_config_versions``) に保存する。yaml/git を runtime の正にしない
(アプリが git を触る anti-pattern の解消)。

- 保存ごとに version 行を append → 履歴が自然に貯まる (任意世代へ revert 可)。
- 現在値 = config_key ごとの最大 version 行の value_json (JSON parse)。
- DB が空の key は ``seed_config_if_absent`` で yaml seed から初回取り込み (起動時)。
- dual backend: ``db_backend.connect`` (PG/SQLite)。DDL の AUTOINCREMENT / ``?`` placeholder は
  ``_PgCursor.execute`` の ``translate_sql`` が吸収するので self-contained に table 化できる。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.logging_config import get_logger
from src.storage.config_schema_v2 import (
    ensure_schema_version_column,
    resolve_effective_schema_version,
    validate_v2_policy_text,
)
from src.storage.db_backend import connect as _backend_connect

_log = get_logger(__name__)

_DDL = """
CREATE TABLE IF NOT EXISTS app_config_versions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    config_key     TEXT    NOT NULL,
    value_json     TEXT    NOT NULL,
    version        INTEGER NOT NULL,
    note           TEXT    NOT NULL DEFAULT '',
    created_at     TEXT    NOT NULL,
    schema_version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_app_config_key_version
    ON app_config_versions(config_key, version);
"""


@dataclass(frozen=True)
class ConfigVersion:
    """1 件の保存履歴 (revert / 監査用)。"""

    version: int
    note: str
    created_at: str
    schema_version: int = 1


_PG_READ_ONLY_SQLSTATE = "25006"  # read_only_sql_transaction
_PG_INSUFFICIENT_PRIVILEGE_SQLSTATE = "42501"  # insufficient_privilege
_SQLITE_READ_ONLY_MARKER = "readonly database"
_READ_ONLY_TRUE = frozenset({"1", "true", "yes", "on"})


def _is_read_only_env() -> bool:
    from src.tools import env

    return env.flag("READ_ONLY", "0").strip().lower() in _READ_ONLY_TRUE


def is_read_only_error(exc: BaseException) -> bool:
    """読み取り専用の接続に書き込み (DDL) を出して拒否された例外か。

    PG は ``ReadOnlySqlTransaction`` (SQLSTATE 25006)、sqlite は
    ``attempt to write a readonly database``。Step B2b (H10) で ``READ_ONLY=1``
    実行時に限り、表単位最小権限ロール ``kuebiko_ro`` が DDL で受ける
    ``InsufficientPrivilege`` (SQLSTATE 42501) も読み取り専用扱いとする
    (full instance での権限設定ミスは隠さない)。
    """
    sqlstate = getattr(exc, "sqlstate", None)
    if sqlstate == _PG_READ_ONLY_SQLSTATE or type(exc).__name__ == "ReadOnlySqlTransaction":
        return True
    if _is_read_only_env() and (
        sqlstate == _PG_INSUFFICIENT_PRIVILEGE_SQLSTATE
        or type(exc).__name__ == "InsufficientPrivilege"
    ):
        return True
    return isinstance(exc, sqlite3.OperationalError) and _SQLITE_READ_ONLY_MARKER in str(exc)


def _open(db_path: Path | None) -> Any:
    conn = _backend_connect(db_path)
    if hasattr(conn, "row_factory"):
        conn.row_factory = sqlite3.Row  # PG wrapper では no-op (dict_row)
    try:
        conn.executescript(_DDL)  # CREATE TABLE/INDEX IF NOT EXISTS (idempotent)
        ensure_schema_version_column(conn)
    except Exception as e:
        # 読み取り専用の接続 (測定の接続等) は DDL を拒否される。表は既にある前提で
        # 続行し、後続の SELECT に任せる (表が無ければそこで大きく落ちる)。
        # 書き込み (save_config の INSERT) は読み取り専用なら従来どおり失敗する。
        # それ以外の例外は握らない。
        if not is_read_only_error(e):
            conn.close()
            raise
        _log.debug("config_store_ddl_skipped_read_only")
        _rollback_quietly(conn)
    return conn


def _rollback_quietly(conn: Any) -> None:
    """失敗した文の後で接続を使える状態に戻す (PG は失敗した文でトランザクションが中断する)。"""
    try:
        conn.rollback()
    except Exception as e:  # noqa: BLE001 — 戻せなくても SELECT 側で表面化する
        _log.debug("config_store_rollback_failed", error=type(e).__name__)


def get_config(
    key: str,
    *,
    schema_version: int | None = None,
    db_path: Path | None = None,
) -> Any | None:
    """key の現在値 (対象 ``schema_version`` の最大 version) を返す。未保存なら None。"""
    eff_sv = resolve_effective_schema_version(key, schema_version)
    conn = _open(db_path)
    try:
        row = conn.execute(
            "SELECT value_json FROM app_config_versions "
            "WHERE config_key=? AND schema_version=? ORDER BY version DESC LIMIT 1",
            (key, eff_sv),
        ).fetchone()
        if row is None:
            return None
        return json.loads(row["value_json"])
    finally:
        conn.close()


def save_config(
    key: str,
    value: Any,
    *,
    note: str = "",
    schema_version: int = 1,
    db_path: Path | None = None,
) -> int:
    """value を新 version として保存。返り値 = 新 version 番号。"""
    validate_v2_policy_text(key, value, schema_version=schema_version)
    conn = _open(db_path)
    try:
        row = conn.execute(
            "SELECT MAX(version) AS mx FROM app_config_versions WHERE config_key=?",
            (key,),
        ).fetchone()
        mx = row["mx"] if row is not None and row["mx"] is not None else 0
        version = int(mx) + 1
        conn.execute(
            "INSERT INTO app_config_versions "
            "(config_key, value_json, version, note, created_at, schema_version) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                key,
                json.dumps(value, ensure_ascii=False),
                version,
                note,
                datetime.now(UTC).isoformat(),
                int(schema_version),
            ),
        )
        conn.commit()
        return version
    finally:
        conn.close()


def seed_config_if_absent(
    key: str,
    value: Any,
    *,
    note: str = "seed (yaml import)",
    schema_version: int = 1,
    db_path: Path | None = None,
) -> bool:
    """key が未保存なら value を version 1 として取り込む。取り込んだら True。"""
    if get_config(key, schema_version=schema_version, db_path=db_path) is not None:
        return False
    save_config(key, value, note=note, schema_version=schema_version, db_path=db_path)
    _log.info("app_config_seeded", key=key, schema_version=schema_version)
    return True


def list_history(
    key: str,
    *,
    limit: int = 50,
    schema_version: int | None = None,
    db_path: Path | None = None,
) -> list[ConfigVersion]:
    """保存履歴 (対象 ``schema_version``、新しい順)。"""
    eff_sv = resolve_effective_schema_version(key, schema_version)
    conn = _open(db_path)
    try:
        rows = conn.execute(
            "SELECT version, note, created_at, schema_version FROM app_config_versions "
            "WHERE config_key=? AND schema_version=? ORDER BY version DESC LIMIT ?",
            (key, eff_sv, limit),
        ).fetchall()
        return [
            ConfigVersion(
                version=int(r["version"]),
                note=r["note"] or "",
                created_at=str(r["created_at"]),
                schema_version=int(r["schema_version"]),
            )
            for r in rows
        ]
    finally:
        conn.close()


def get_config_version(key: str, version: int, *, db_path: Path | None = None) -> Any | None:
    """特定 version の値を返す (revert 用)。"""
    pair = get_config_version_with_schema(key, version, db_path=db_path)
    return pair[0] if pair is not None else None


def get_config_version_with_schema(
    key: str, version: int, *, db_path: Path | None = None
) -> tuple[Any, int] | None:
    """特定 version の ``(value, schema_version)`` を返す (形式跨ぎ revert 拒否用)。"""
    conn = _open(db_path)
    try:
        row = conn.execute(
            "SELECT value_json, schema_version FROM app_config_versions "
            "WHERE config_key=? AND version=?",
            (key, version),
        ).fetchone()
        if row is None:
            return None
        return json.loads(row["value_json"]), int(row["schema_version"])
    finally:
        conn.close()


_PROTECTED_NOTE_KEYWORDS: tuple[str, ...] = ("seed", "revert", "milestone")


def _is_protected_version(version: int, note: str) -> bool:
    if version <= 1:
        return True
    low = (note or "").casefold()
    return any(kw in low for kw in _PROTECTED_NOTE_KEYWORDS)


def compact_config_versions(
    key: str,
    *,
    keep_latest: int = 50,
    dry_run: bool = False,
    db_path: Path | None = None,
) -> int:
    """指定 key の中間版履歴を圧縮し、削除対象件数を返す (Phase 0-06)。

    各 ``schema_version`` ごとに最新 ``keep_latest`` 版と、v1 および
    ``note`` に ``seed`` / ``revert`` / ``milestone`` を含む保護行を残す。
    """
    if keep_latest < 1:
        raise ValueError("keep_latest must be >= 1")
    conn = _open(db_path)
    try:
        rows = conn.execute(
            "SELECT id, version, note, schema_version FROM app_config_versions "
            "WHERE config_key=? ORDER BY schema_version ASC, version DESC",
            (key,),
        ).fetchall()
        seen_by_sv: dict[int, int] = {}
        delete_ids: list[int] = []
        for r in rows:
            sv = int(r["schema_version"])
            rank = seen_by_sv.get(sv, 0) + 1
            seen_by_sv[sv] = rank
            if rank <= keep_latest:
                continue
            if _is_protected_version(int(r["version"]), str(r["note"] or "")):
                continue
            delete_ids.append(int(r["id"]))
        if dry_run or not delete_ids:
            return len(delete_ids)
        placeholders = ",".join("?" for _ in delete_ids)
        conn.execute(
            f"DELETE FROM app_config_versions WHERE id IN ({placeholders})",  # noqa: S608
            tuple(delete_ids),
        )
        conn.commit()
        _log.info(
            "config_versions_compacted", key=key, deleted=len(delete_ids), keep_latest=keep_latest
        )
        return len(delete_ids)
    finally:
        conn.close()


def compact_all_config_versions(
    *,
    keep_latest: int = 20,
    dry_run: bool = False,
    db_path: Path | None = None,
) -> dict[str, int]:
    """全 config_key の中間版履歴を圧縮し、key ごとの削除件数を返す (Step B4 / 3A)。"""
    conn = _open(db_path)
    try:
        rows = conn.execute(
            "SELECT DISTINCT config_key FROM app_config_versions ORDER BY config_key"
        ).fetchall()
        keys = [str(r["config_key"]) for r in rows]
    finally:
        conn.close()
    out: dict[str, int] = {}
    for k in keys:
        deleted = compact_config_versions(
            k, keep_latest=keep_latest, dry_run=dry_run, db_path=db_path
        )
        if deleted > 0:
            out[k] = deleted
    return out
