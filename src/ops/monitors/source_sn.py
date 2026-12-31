"""低 S/N 情報源監視 (Phase 1-07: M3 Monitor `source_sn`)。

直近 30 日で 20 件以上収集しているにもかかわらず、有用到達率
(high/critical・速報/ブリーフ配信・ランサム地図寄与・PIR 一致のいずれか)
が 1.0% 未満のフィードを ``source.low_sn:<sid>`` として警告する。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from src.ops.findings import Finding, source_sid
from src.storage.event_time import event_ts_dt_sql

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

MIN_FEED_ARTICLES_30D = 20
LOW_SN_PCT_THRESHOLD = 1.0


def check_source_sn(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    """直近 30 日で低 S/N (有用到達率 < 1%) のフィードを検知する。"""
    now_utc = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
    since_30d = (now_utc - timedelta(days=30)).isoformat()
    dt_expr = event_ts_dt_sql("a.")
    with repo._connect() as con:
        rows = con.execute(
            "SELECT COALESCE(NULLIF(a.feed_title, ''), '(unknown)') AS feed_title, "  # noqa: S608
            "  COUNT(DISTINCT a.article_id) AS total_cnt, "
            "  COUNT(DISTINCT CASE WHEN a.importance IN ('high','critical') "
            "    OR a.posted_channel IN ('alert','vuln','japan_watch','brief') "
            "    OR COALESCE(a.is_ransomware, 0) = 1 "
            "    OR EXISTS ("
            "      SELECT 1 FROM article_entities e "
            "      WHERE e.article_id = a.article_id AND e.entity_type = 'pir'"
            "    ) THEN a.article_id END) AS useful_cnt "
            "FROM articles a "
            f"WHERE {dt_expr} >= datetime(?) "
            "GROUP BY COALESCE(NULLIF(a.feed_title, ''), '(unknown)') "
            "HAVING COUNT(DISTINCT a.article_id) >= ?",
            (since_30d, MIN_FEED_ARTICLES_30D),
        ).fetchall()

    findings: list[Finding] = []
    for r in rows:
        feed = str(r["feed_title"])
        total = int(r["total_cnt"] or 0)
        useful = int(r["useful_cnt"] or 0)
        pct = 100.0 * useful / max(1, total)
        if pct < LOW_SN_PCT_THRESHOLD:
            findings.append(
                Finding(
                    key=f"source.low_sn:{source_sid(feed)}",
                    severity="info",
                    title=f"低 S/N フィード候補: {feed} ({useful}/{total} 件 = {pct:.1f}%)",
                    detail={
                        "feed_title": feed,
                        "total_30d": total,
                        "useful_30d": useful,
                        "useful_pct": round(pct, 2),
                    },
                )
            )
    return findings


__all__ = ["LOW_SN_PCT_THRESHOLD", "MIN_FEED_ARTICLES_30D", "check_source_sn"]
