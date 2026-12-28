"""配信チャンネルの単一媒体集中を検知する M3 監視 (JB-11)。"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository

CONCENTRATION_SHARE = 0.5
CONCENTRATION_MIN_N = 50
CONCENTRATION_WINDOW_DAYS = 30
CONCENTRATION_CHANNELS: tuple[str, ...] = ("alert", "japan_watch")


def check_delivery(repo: RunHistoryRepository, now: datetime) -> list[Finding]:
    """直近 30 日で alert / japan_watch が 1 媒体に 50% 超集中していれば info 所見を返す。"""
    since_iso = (now - timedelta(days=CONCENTRATION_WINDOW_DAYS)).isoformat()
    placeholders = ", ".join("?" for _ in CONCENTRATION_CHANNELS)
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            f"""
            SELECT posted_channel AS ch,
                   COALESCE(NULLIF(feed_title, ''), feed_url, 'unknown') AS feed,
                   COUNT(*) AS n
              FROM articles
             WHERE status = 'posted'
               AND duplicate_of IS NULL
               AND analysis_only IS NULL
               AND posted_channel IN ({placeholders})
               AND created_at >= ?
             GROUP BY posted_channel, COALESCE(NULLIF(feed_title, ''), feed_url, 'unknown')
            """,  # noqa: S608 — placeholders のみ
            (*CONCENTRATION_CHANNELS, since_iso),
        ).fetchall()

    by_channel: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for r in rows:
        by_channel[str(r["ch"])].append((str(r["feed"]), int(r["n"] or 0)))

    findings: list[Finding] = []
    for channel in CONCENTRATION_CHANNELS:
        entries = by_channel.get(channel, [])
        total = sum(cnt for _, cnt in entries)
        if total < CONCENTRATION_MIN_N:
            continue
        top_feed, top_n = max(entries, key=lambda pair: (pair[1], pair[0]))
        share = top_n / total
        if share > CONCENTRATION_SHARE:
            share_pct = round(share * 100.0, 1)
            findings.append(
                Finding(
                    key=f"delivery.concentration:{channel}",
                    severity="info",
                    title=(
                        f"単一媒体集中 ({channel}): {top_feed} が {share_pct:.1f}%"
                        f" ({top_n}/{total} 件 / 30d)"
                    ),
                    detail={"share_pct": share_pct, "n": total, "top_feed": top_feed},
                )
            )
    return findings
