"""``kev_observations`` の読み書き (P0)。本文を持たない小さな事実の表。

最初に知った時刻が検知の時刻なので、同じ CVE の再記録は上書きしない。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any, Protocol

from src.cti.kev_observation import lag_days


class _Repo(Protocol):
    def _connect(self) -> Any: ...


def _as_utc(raw: object) -> datetime:
    dt = raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw))
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def record_observations(
    repo: _Repo, entries: Sequence[tuple[str, date | None]], *, observed_at: datetime
) -> int:
    """新しく見つけた KEV 入りを記録する。既に在る CVE は無視。書いた件数を返す。"""
    if not entries:
        return 0
    stamp = _as_utc(observed_at).isoformat()
    written = 0
    with repo._connect() as conn:  # noqa: SLF001
        for cve, added in entries:
            cur = conn.execute(
                "INSERT OR IGNORE INTO kev_observations (cve, kev_added, observed_at)"
                " VALUES (?, ?, ?)",
                (cve.upper(), added.isoformat() if added else None, stamp),
            )
            written += max(int(getattr(cur, "rowcount", 0) or 0), 0)
    return written


def fetch_lags(repo: _Repo, *, since: datetime) -> list[int]:
    """``since`` 以降に検知した KEV 入りの遅れ (日)。掲載日が不明な行は除く。"""
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            "SELECT kev_added, observed_at FROM kev_observations WHERE observed_at >= ?",
            (_as_utc(since).isoformat(),),
        ).fetchall()
    out: list[int] = []
    for r in rows:
        added = date.fromisoformat(str(r["kev_added"])[:10]) if r["kev_added"] else None
        lag = lag_days(added, _as_utc(r["observed_at"]))
        if lag is not None:
            out.append(lag)
    return out
