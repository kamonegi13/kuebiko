"""影の記録の構造化ログ (``shadow_events`` テーブル、2026-11-27)。

shadow 旗の判断材料 (structlog の stdout 行) はコンテナ再作成で消えるため、許可リストの
イベントだけを ``src/ops/shadow_event_sink.py`` が (event, ts, payload) として残す。
payload は機密キー・長い文字列を除いた JSON。retention は maintenance の purge (180 日)。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from src.storage.repo_base import RunHistoryRepositoryBase
from src.storage.row_mappers import _to_iso

# (event, ts ISO UTC, payload_json)
ShadowEventRow = tuple[str, str, str]


class ShadowEventsMixin(RunHistoryRepositoryBase):
    """``shadow_events`` テーブルの読み書き。"""

    def record_shadow_events(self: Any, rows: Sequence[ShadowEventRow]) -> int:
        """追記する。空入力は 0。"""
        if not rows:
            return 0
        with self._connect() as conn:
            conn.executemany(
                "INSERT INTO shadow_events (event, ts, payload_json) VALUES (?, ?, ?)",
                list(rows),
            )
        return len(rows)

    def count_shadow_events(self: Any, event: str, since: datetime) -> int:
        """``since`` 以降の ``event`` の件数。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM shadow_events WHERE event = ? AND ts >= ?",
                (event, _to_iso(since)),
            ).fetchone()
        return int(row["n"]) if row else 0

    def purge_shadow_events(self: Any, days: int) -> int:
        cutoff = _to_iso(datetime.now(UTC) - timedelta(days=days))
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM shadow_events WHERE ts < ?", (cutoff,))
            return int(cur.rowcount or 0)


__all__ = ["ShadowEventRow", "ShadowEventsMixin"]
