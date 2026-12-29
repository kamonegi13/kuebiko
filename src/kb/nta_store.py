"""Cold NTA 法人番号集計 SQLite 読取ストア (Tier C: data/kb/nta_houjin.sqlite / KB-1-04)。

設計契約:
- M6: ``mode=ro&immutable=1`` で開き、更新側の原子 ``os.replace()`` を妨げない。
- M-b: 60 秒 TTL ごとに ``(st_ino, st_mtime_ns)`` を検査し、原子置換を検知したら再接続する。
- H10: ``nta_meta.norm_version`` が ``NORM_VERSION`` と不一致なら警告を出して安全無効化する。
- NFR-05: ファイル不在・破損・読取失敗でも例外を投げず ``None`` を返す (フェイルオープン)。
"""

from __future__ import annotations

import contextlib
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from src.kb.normalize import NORM_VERSION, org_match_key
from src.logging_config import get_logger

_log = get_logger(__name__)

DEFAULT_NTA_SQLITE_PATH = Path("data/kb/nta_houjin.sqlite")
DEFAULT_TTL_SECONDS = 60.0


@dataclass(frozen=True)
class NTAHit:
    """Cold NTA 集計索引の 1 件ヒット (country_only='JP' 確認専用)。"""

    norm_key: str
    corp_count: int
    unique_corp_number: str | None
    pref_codes: frozenset[str]
    has_gov_or_muni: bool


def _open_nta_ro(uri: str) -> sqlite3.Connection:
    """Cold NTA SQLite を読取専用 (immutable) で開く。閉鎖責任は NTAStore._close_locked。"""
    con = sqlite3.connect(uri, uri=True, check_same_thread=False)
    return con


class NTAStore:
    """スレッド安全・フェイルオープン・inode 追従つきの読取専用 NTA SQLite ストア。"""

    def __init__(
        self,
        path: Path = DEFAULT_NTA_SQLITE_PATH,
        *,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
    ) -> None:
        self._path = path
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._con: sqlite3.Connection | None = None
        self._file_sig: tuple[int, int] | None = None
        self._last_checked: float = 0.0
        self._available: bool = False
        self._version_tag: str = ""

    @property
    def available(self) -> bool:
        with self._lock:
            self._ensure_fresh_locked()
            return self._available

    @property
    def version_tag(self) -> str:
        with self._lock:
            self._ensure_fresh_locked()
            return self._version_tag

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        if self._con is not None:
            with contextlib.suppress(sqlite3.Error):
                self._con.close()
            self._con = None
        self._file_sig = None
        self._available = False
        self._version_tag = ""

    def _ensure_fresh_locked(self) -> None:
        now = time.monotonic()
        if self._last_checked > 0.0 and (now - self._last_checked) < self._ttl:
            return
        self._last_checked = now
        try:
            st = self._path.stat()
        except OSError:
            self._close_locked()
            return
        sig = (st.st_ino, st.st_mtime_ns)
        if self._con is not None and self._file_sig == sig:
            return
        self._close_locked()
        uri = f"file:{self._path.resolve().as_posix()}?mode=ro&immutable=1"
        opened: sqlite3.Connection | None = None
        try:
            opened = _open_nta_ro(uri)
            meta = dict(opened.execute("SELECT key, value FROM nta_meta").fetchall())
        except sqlite3.Error as e:
            if opened is not None:
                opened.close()
            _log.warning("kb_nta_open_failed", path=str(self._path), error=str(e))
            return
        norm_ver = str(meta.get("norm_version") or "")
        if norm_ver != NORM_VERSION:
            _log.warning(
                "kb_nta_norm_version_mismatch",
                path=str(self._path),
                db_norm=norm_ver,
                code_norm=NORM_VERSION,
            )
            opened.close()
            return
        self._con = opened
        self._file_sig = sig
        self._version_tag = str(meta.get("version_tag") or "")
        self._available = True

    def lookup(self, raw_or_norm: str, *, already_normalized: bool = False) -> NTAHit | None:
        """``norm_key`` で Cold NTA 集計索引を引く。不在・障害時は None。"""
        nkey = raw_or_norm if already_normalized else org_match_key(raw_or_norm)
        if not nkey:
            return None
        with self._lock:
            self._ensure_fresh_locked()
            if not self._available or self._con is None:
                return None
            try:
                row = self._con.execute(
                    "SELECT corp_count, unique_corp_number, pref_codes, has_gov_or_muni "
                    "FROM nta_norm_index WHERE norm_key = ?",
                    (nkey,),
                ).fetchone()
            except sqlite3.Error as e:
                _log.warning("kb_nta_query_failed", error=str(e))
                return None
        if row is None:
            return None
        prefs = frozenset(p for p in str(row[2] or "").split(",") if p)
        return NTAHit(
            norm_key=nkey,
            corp_count=int(row[0]),
            unique_corp_number=str(row[1]) if row[1] else None,
            pref_codes=prefs,
            has_gov_or_muni=bool(row[3]),
        )
