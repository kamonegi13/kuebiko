"""M9(a) 同一事象の不一致 4 指標を週次/常設で集計して所見化する (AN-01/03/04/17)。

すべての検査は SELECT のみ。PostgreSQL では ``SET statement_timeout='20s'`` を流してから実行する。
例外が起きた場合は ``None`` を返し、M3 の所見を誤って解決済みにしない。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from src.logging_config import get_logger
from src.ops.findings import Finding
from src.storage import db_backend
from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

_TIMEOUT = "20s"
_WINDOW_DAYS = 7
_DOUBLE_PUSH_HOURS = 48
_SPLIT_SUPPRESSION_RATE = 0.15
_SPLIT_SUPPRESSION_MIN = 10
_MULTI_SITUATION_RATE = 0.15
_ML_LLM_DISAGREE_RATE = 0.40


def _latest_members(conn: Any, *, is_pg: bool) -> dict[str, str]:
    """article_id -> 最新の生きた event_item id (merged_into が空)。"""
    if is_pg:
        rows = conn.execute(
            """
            SELECT DISTINCT ON (m.article_id) m.article_id, i.id AS item_id
              FROM event_item_members m
              JOIN event_items i ON i.id = m.item_id
             WHERE (i.merged_into IS NULL OR i.merged_into = '')
             ORDER BY m.article_id, m.joined_at DESC
            """
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT m.article_id, i.id AS item_id
              FROM event_item_members m
              JOIN event_items i ON i.id = m.item_id
             WHERE (i.merged_into IS NULL OR i.merged_into = '')
             ORDER BY m.joined_at ASC
            """
        ).fetchall()
    return {str(r[0]): str(r[1]) for r in rows}


def _check_split_suppression(conn: Any, *, lm: dict[str, str], since_iso: str) -> list[Finding]:
    """抑止した記事と根が別アイテムの割合が 15% 超かつ 10 件以上 (層ごと)。"""
    rows = conn.execute(
        """
        SELECT article_id, duplicate_of, COALESCE(failure_reason, '')
          FROM articles
         WHERE duplicate_of IS NOT NULL AND duplicate_of <> ''
           AND created_at >= ?
        """,
        (since_iso,),
    ).fetchall()
    totals: dict[str, int] = {}
    splits: dict[str, int] = {}
    for aid, dup_of, reason in rows:
        item_a = lm.get(str(aid))
        item_b = lm.get(str(dup_of))
        if item_a is None or item_b is None:
            continue
        layer = str(reason).split(":", 1)[0] or "unknown"
        totals[layer] = totals.get(layer, 0) + 1
        if item_a != item_b:
            splits[layer] = splits.get(layer, 0) + 1

    over_layers: dict[str, str] = {}
    total_splits = 0
    total_checked = 0
    for layer, total in sorted(totals.items()):
        split = splits.get(layer, 0)
        if (
            split >= _SPLIT_SUPPRESSION_MIN
            and total > 0
            and (split / total) > _SPLIT_SUPPRESSION_RATE
        ):
            over_layers[layer] = f"{split}/{total}"
            total_splits += split
            total_checked += total
    if not over_layers:
        return []
    return [
        Finding(
            key="sameness.split_suppression",
            severity="warn",
            title=f"重複抑止と事象群化の食い違いが閾値超過 ({total_splits}/{total_checked} 件)",
            detail={"splits": total_splits, "total": total_checked, "layers": str(over_layers)},
        )
    ]


def _check_double_push(conn: Any, *, lm: dict[str, str], since_iso: str) -> list[Finding]:
    """同じアイテム・同じ ch に 48 時間以内の配信が 2 通以上。"""
    rows = conn.execute(
        """
        SELECT article_id, posted_channel, discord_message_id, created_at
          FROM articles
         WHERE COALESCE(discord_message_id, '') <> ''
           AND COALESCE(posted_channel, '') <> ''
           AND created_at >= ?
        """,
        (since_iso,),
    ).fetchall()
    groups: dict[tuple[str, str], list[tuple[str, datetime]]] = {}
    for aid, ch, msg_id, created_at in rows:
        item_id = lm.get(str(aid))
        if item_id is None:
            continue
        ts = (
            created_at
            if isinstance(created_at, datetime)
            else datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        )
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        groups.setdefault((item_id, str(ch)), []).append((str(msg_id), ts))

    by_channel: dict[str, int] = {}
    for (_item_id, ch), entries in groups.items():
        distinct_msgs = {m for m, _ in entries}
        if len(distinct_msgs) < 2:
            continue
        times = [t for _, t in entries]
        if (max(times) - min(times)) <= timedelta(hours=_DOUBLE_PUSH_HOURS):
            by_channel[ch] = by_channel.get(ch, 0) + 1

    total = sum(by_channel.values())
    if total == 0:
        return []
    return [
        Finding(
            key="sameness.double_push",
            severity="info",
            title=f"同一事象の 48h 内重複通知が {total} 件あります",
            detail={"count": total, "by_channel": str(dict(sorted(by_channel.items())))},
        )
    ]


def _check_multi_situation(conn: Any, *, lm: dict[str, str]) -> list[Finding]:
    """2 本以上の active な event 情勢に入るアイテムの割合が 15% 超。"""
    rows = conn.execute(
        """
        SELECT e.situation_id, e.article_id
          FROM situation_evidence e
          JOIN situations s ON s.situation_id = e.situation_id
         WHERE s.kind = 'event' AND s.status = 'active'
        """
    ).fetchall()
    sits_by_item: dict[str, set[str]] = {}
    for sid, aid in rows:
        item_id = lm.get(str(aid))
        if item_id is None:
            continue
        sits_by_item.setdefault(item_id, set()).add(str(sid))
    total = len(sits_by_item)
    if total == 0:
        return []
    multi = sum(1 for sids in sits_by_item.values() if len(sids) > 1)
    rate = multi / total
    if rate <= _MULTI_SITUATION_RATE:
        return []
    return [
        Finding(
            key="sameness.multi_situation",
            severity="info",
            title=f"複数情勢にまたがる事象が {multi}/{total} 件 ({rate:.1%}) です",
            detail={"multi": multi, "total": total, "rate": round(rate, 4)},
        )
    ]


def _check_ml_llm_disagree(conn: Any, *, is_pg: bool, since_iso: str) -> list[Finding]:
    """event_pair_shadow で ML 参加のうち LLM が別とする割合が 40% 超。"""
    if not is_pg:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='event_pair_shadow'"
        ).fetchone()
        if exists is None:
            return []
    else:
        exists = conn.execute(
            "SELECT 1 FROM pg_stat_user_tables WHERE relname='event_pair_shadow'"
        ).fetchone()
        if exists is None:
            return []
    row = conn.execute(
        """
        SELECT SUM(CASE WHEN llm_same = 0 THEN 1 ELSE 0 END), COUNT(*)
          FROM event_pair_shadow
         WHERE ml_joined = 1 AND observed_at >= ?
        """,
        (since_iso,),
    ).fetchone()
    if row is None or not row[1]:
        return []
    disagree = int(row[0] or 0)
    total = int(row[1])
    rate = disagree / total
    if rate <= _ML_LLM_DISAGREE_RATE:
        return []
    return [
        Finding(
            key="sameness.ml_llm_disagree",
            severity="info",
            title=f"群化 ML と影 LLM の不一致が {disagree}/{total} 組 ({rate:.1%}) です",
            detail={"disagree": disagree, "total": total, "rate": round(rate, 4)},
        )
    ]


def _run_checks(conn: Any, *, is_pg: bool, since_iso: str) -> list[Finding]:
    lm = _latest_members(conn, is_pg=is_pg)
    findings: list[Finding] = []
    findings.extend(_check_split_suppression(conn, lm=lm, since_iso=since_iso))
    findings.extend(_check_double_push(conn, lm=lm, since_iso=since_iso))
    findings.extend(_check_multi_situation(conn, lm=lm))
    findings.extend(_check_ml_llm_disagree(conn, is_pg=is_pg, since_iso=since_iso))
    return findings


def run_sameness_monitor(
    repo: RunHistoryRepository,
    now: datetime,
) -> list[Finding] | None:
    """同一事象の不一致 4 指標を点検し Finding 一覧を返す (DB 障害時は None)。"""
    is_pg = db_backend.is_pg_enabled()
    since_iso = (now.astimezone(UTC) - timedelta(days=_WINDOW_DAYS)).isoformat()
    try:
        with repo._connect() as conn:  # noqa: SLF001
            if is_pg:
                with db_backend.atomic(conn):
                    conn.execute(f"SET LOCAL statement_timeout = '{_TIMEOUT}'")
                    return _run_checks(conn, is_pg=True, since_iso=since_iso)
            return _run_checks(conn, is_pg=False, since_iso=since_iso)
    except Exception as exc:  # noqa: BLE001 — 障害時は None で既知所見を誤解決させない
        _log.warning("sameness_monitor_failed", error=type(exc).__name__)
        return None


__all__ = ["run_sameness_monitor"]
