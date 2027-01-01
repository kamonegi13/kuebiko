"""source_fetch_health の孤立行 (旧 URL 残留) 判定・安全掃除ヘルパ (Step A1 / 1F / M4)。

- URL 変更前の旧 ``source_key`` が ``source_fetch_health`` に残り偽の ``sources.fetch_error:*``
  を出し続ける問題を防ぐ。
- 安全ガード (M4):
  1. 現行設定 URL の取得が空または例外時は掃除・除外を行わない (fail-safe)。
  2. 48 時間以内に更新された行は保護 (移行直後・新規追加の誤削除防止)。
  3. 削除割合が全体の 20% を超える場合は異常とみなし中止する。
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.logging_config import get_logger

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

ORPHAN_GRACE_HOURS = 48
MAX_ORPHAN_DELETE_RATIO = 0.20


def _norm_key(url: str) -> str:
    return url.strip().rstrip("/").lower()


def active_configured_source_keys(db_path: Path | None = None) -> frozenset[str] | None:
    """現行設定 (feeds / watchers / scrapers) の URL 集合を正規化して返す。取得不能時は None。"""
    _ = db_path
    try:
        from src.sources.source_store import TransportT, load_entries

        keys: set[str] = set()
        transports: tuple[TransportT, ...] = ("rss", "sitemap", "html_scraper")
        for transport in transports:
            for entry in load_entries(transport):
                for field in ("url", "sitemap_url", "listing_url", "base_url"):
                    val = entry.get(field)
                    if isinstance(val, str) and val.strip():
                        keys.add(_norm_key(val))
        return frozenset(keys) if keys else None
    except Exception as e:  # noqa: BLE001 — fail-safe: 取得失敗時は除外・掃除を行わない
        _log.warning("active_source_keys_load_failed", error=str(e))
        return None


def _parse_dt(raw: object) -> datetime | None:
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw.astimezone(UTC)
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def is_orphaned_health_row(
    row: Any,
    active_keys: Collection[str] | None,
    now: datetime,
    *,
    grace_hours: int = ORPHAN_GRACE_HOURS,
) -> bool:
    """現行設定に存在せず、かつ ``grace_hours`` 以上更新されていない孤立行なら True。"""
    if not active_keys:
        return False
    key = _norm_key(str(getattr(row, "source_key", "") or ""))
    if not key or key in active_keys:
        return False
    updated = _parse_dt(getattr(row, "updated_at", None))
    if updated is None:
        return False
    now_utc = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
    return updated < (now_utc - timedelta(hours=grace_hours))


def purge_orphaned_source_fetch_health(
    repo: RunHistoryRepository,
    now: datetime,
    *,
    active_keys: Collection[str] | None = None,
    grace_hours: int = ORPHAN_GRACE_HOURS,
    max_delete_ratio: float = MAX_ORPHAN_DELETE_RATIO,
) -> int:
    """孤立した旧 source_key 行を安全ガード付きで削除し、削除件数を返す。"""
    configured = (
        active_keys
        if active_keys is not None
        else active_configured_source_keys(db_path=repo.db_path)
    )
    if not configured:
        return 0
    rows = repo.list_source_fetch_health()
    if not rows:
        return 0
    orphans = [
        r.source_key
        for r in rows
        if is_orphaned_health_row(r, configured, now, grace_hours=grace_hours)
    ]
    if not orphans:
        return 0
    ratio = len(orphans) / len(rows)
    if ratio > max_delete_ratio:
        _log.warning(
            "orphan_source_health_purge_aborted",
            orphans=len(orphans),
            total=len(rows),
            ratio=round(ratio, 3),
            max_ratio=max_delete_ratio,
        )
        return 0
    marks = ",".join("?" for _ in orphans)
    with repo._connect() as conn:  # noqa: SLF001
        cur = conn.execute(
            f"DELETE FROM source_fetch_health WHERE source_key IN ({marks})",  # noqa: S608
            tuple(orphans),
        )
        deleted = int(cur.rowcount or 0)
    _log.info("orphan_source_health_purged", deleted=deleted, keys=orphans[:10])
    return deleted
