"""新規 KEV の単独事象化 (Phase 1-06b)。

関連記事が 0 件の新規 CISA KEV であっても、KEV 登録日を錨 (``first_reported_at``)
として ``event_items`` へ ``origin = 'kev_standalone'`` の単独事象を自動作成する。

- 既に当該 CVE を含む活性 ``event_item`` が存在する場合は重複作成しない (冪等)。
- 既存列 ``event_items.origin`` を再利用し、新テーブル・新列は追加しない。
- 空事象掃除・監視モニターからは ``origin = 'kev_standalone'`` を除外対象として明示する。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from src.logging_config import get_logger

_log = get_logger(__name__)

ORIGIN_KEV_STANDALONE = "kev_standalone"


@dataclass(frozen=True)
class KevStandaloneResult:
    """KEV 単独事象化の実行結果。"""

    checked: int
    created: int
    skipped_existing: int
    created_ids: tuple[str, ...] = ()


def kev_standalone_item_id(cve: str) -> str:
    """KEV 単独事象の決定論的 ID (冪等キー)。"""
    return f"kev:{cve.strip().upper()}"


def _has_existing_event_for_cve(conn: Any, cve: str, item_id: str) -> bool:
    row_item = conn.execute(
        "SELECT 1 FROM event_items WHERE id = ? AND merged_into IS NULL LIMIT 1",
        (item_id,),
    ).fetchone()
    if row_item is not None:
        return True
    row_art = conn.execute(
        "SELECT 1 FROM article_entities ae "
        "JOIN event_item_members em ON em.article_id = ae.article_id "
        "JOIN event_items ei ON ei.id = em.item_id "
        "WHERE ae.entity_type = 'cve' AND UPPER(ae.value) = ? "
        "AND ei.merged_into IS NULL LIMIT 1",
        (cve,),
    ).fetchone()
    return row_art is not None


def create_standalone_kev_events(
    repo: Any,
    fresh_entries: Sequence[tuple[str, date | None]],
    *,
    now: datetime | None = None,
) -> KevStandaloneResult:
    """関連記事 0 件の新規 KEV を ``origin='kev_standalone'`` で事象登録する。"""
    at = now or datetime.now(UTC)
    at_iso = at.isoformat()
    created_ids: list[str] = []
    skipped = 0

    with repo._connect() as conn:  # noqa: SLF001
        for raw_cve, added_date in fresh_entries:
            cve = str(raw_cve or "").strip().upper()
            if not cve:
                continue
            item_id = kev_standalone_item_id(cve)
            if _has_existing_event_for_cve(conn, cve, item_id):
                skipped += 1
                continue
            anchor_iso = (
                datetime(added_date.year, added_date.month, added_date.day, tzinfo=UTC).isoformat()
                if added_date is not None
                else at_iso
            )
            conn.execute(
                "INSERT INTO event_items ("
                "  id, origin, status, change_kind, current_version, importance,"
                "  best_source_tier, independent_sources, state_media_count,"
                "  unclassified_sources, first_reported_at, last_reported_at,"
                "  created_at, updated_at"
                ") VALUES ("
                "  ?, ?, 'active', 'kev_added', 0, 'high', 'official', 1, 0, 0, ?, ?, ?, ?"
                ")",
                (item_id, ORIGIN_KEV_STANDALONE, anchor_iso, anchor_iso, at_iso, at_iso),
            )
            created_ids.append(item_id)
            _log.info("kev_standalone_event_created", item_id=item_id, cve=cve, anchor=anchor_iso)

    return KevStandaloneResult(
        checked=len(fresh_entries),
        created=len(created_ids),
        skipped_existing=skipped,
        created_ids=tuple(created_ids),
    )


__all__ = [
    "ORIGIN_KEV_STANDALONE",
    "KevStandaloneResult",
    "create_standalone_kev_events",
    "kev_standalone_item_id",
]
