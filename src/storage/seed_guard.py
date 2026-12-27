"""設定 DB 消失の番人 (FL-12 / W-2-1-13)。

PG の volume が失われて ``app_config_versions`` が 0 行になった状態で起動すると、
通常の初回起動と同様に古い YAML seed を自動で流し込んで誤配信してしまう。
bind mount 配下 (``data/config_initialized.json``) に初期化済み印を残し、
「印があるのに ``app_config_versions`` が 0 行」を検知したら seed とスケジューラを止め、
CLI は終了コード 2 で拒否する。
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from src.logging_config import get_logger
from src.storage.db_backend import connect as _backend_connect
from src.storage.db_backend import is_pg_enabled
from src.tools import env

_log = get_logger(__name__)

MARKER = "data/config_initialized.json"
ALLOW_EMPTY_ENV = "CONFIG_SEED_ALLOW_EMPTY"

_REPO_ROOT = Path(__file__).resolve().parents[2]
# tests/conftest.py が実リポジトリの data/config_initialized.json を読み書きしないための隔離 seam
_TEST_DATA_DIR: Path | None = None


def _resolve_marker_path(project_root: Path) -> Path:
    if _TEST_DATA_DIR is not None and project_root.resolve() == _REPO_ROOT:
        return _TEST_DATA_DIR / "config_initialized.json"
    return project_root / MARKER


def _is_missing_table_error(exc: BaseException) -> bool:
    if getattr(exc, "sqlstate", None) == "42P01":
        return True
    if type(exc).__name__ == "UndefinedTable":
        return True
    return isinstance(exc, sqlite3.OperationalError) and "no such table" in str(exc).lower()


def _count_config_rows(db_path: Path | None = None) -> int:
    """app_config_versions の行数を返す (表や SQLite ファイル自体が無い場合は 0)。"""
    if not is_pg_enabled() and db_path is not None and not db_path.exists():
        return 0
    conn = _backend_connect(db_path)
    try:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM app_config_versions").fetchone()
        if row is None:
            return 0
        if isinstance(row, dict):
            return int(row.get("cnt", 0))
        try:
            return int(row["cnt"])
        except (KeyError, IndexError, TypeError):
            return int(row[0])
    except Exception as exc:
        if _is_missing_table_error(exc):
            return 0
        raise
    finally:
        conn.close()


def config_was_lost(project_root: Path, *, db_path: Path | None = None) -> bool:
    """marker があり、``app_config_versions`` が 0 行なら True。

    ``CONFIG_SEED_ALLOW_EMPTY=1`` が立っているときは意図した再初期化とみなし False。
    """
    if env.flag(ALLOW_EMPTY_ENV, "0").strip() == "1":
        return False
    marker = _resolve_marker_path(project_root)
    if not marker.exists():
        return False
    return _count_config_rows(db_path) == 0


def write_marker(project_root: Path, *, db_path: Path | None = None) -> None:
    """config があるとき marker を atomic に書く (中身は作成日だけ)。"""
    marker = _resolve_marker_path(project_root)
    if marker.exists():
        return
    if _count_config_rows(db_path) == 0:
        return
    marker.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"created_at": datetime.now(UTC).date().isoformat()}) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".config_init_", suffix=".tmp", dir=str(marker.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, marker)
        _log.info("config_initialized_marker_written", path=str(marker))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
