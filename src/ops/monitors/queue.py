"""承認待ちキュー・未送信 ops 通知の M3 監視 (JB-16 手順 4)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository

_PROPOSALS_WARN_COUNT = 10
_PROPOSALS_WARN_AGE_DAYS = 14


def check_queue(repo: RunHistoryRepository, now: datetime) -> list[Finding]:
    """承認待ちのアクター提案と 24h 超の未送信 ops 通知を Finding で返す。"""
    findings: list[Finding] = []
    cutoff_24h = (now - timedelta(hours=24)).isoformat()

    with repo._connect() as conn:  # noqa: SLF001
        prop_row = conn.execute(
            "SELECT COUNT(*) AS n, MIN(created_at) AS oldest"
            " FROM actor_update_proposals WHERE status = 'pending'"
        ).fetchone()
        pending = int(prop_row["n"] or 0) if prop_row is not None else 0
        oldest_days = 0
        if pending > 0 and prop_row is not None and prop_row["oldest"]:
            oldest = datetime.fromisoformat(str(prop_row["oldest"]))
            oldest = oldest.replace(tzinfo=UTC) if oldest.tzinfo is None else oldest.astimezone(UTC)
            oldest_days = max(0, (now - oldest).days)
        if pending >= _PROPOSALS_WARN_COUNT or (
            pending > 0 and oldest_days >= _PROPOSALS_WARN_AGE_DAYS
        ):
            findings.append(
                Finding(
                    key="queue.actor_proposals",
                    severity="info",
                    title=f"アクター提案 pending {pending} 件 (最古 {oldest_days} 日、要レビュー)",
                    detail={"pending": pending, "oldest_days": oldest_days},
                )
            )

        unsent_row = conn.execute(
            "SELECT COUNT(*) AS n FROM ops_notices"
            " WHERE sent = 0 AND importance IN ('high', 'medium') AND created_at < ?",
            (cutoff_24h,),
        ).fetchone()
        unsent = int(unsent_row["n"] or 0) if unsent_row is not None else 0
        if unsent > 0:
            findings.append(
                Finding(
                    key="notify.unsent",
                    severity="warn",
                    title=f"24 時間超の未送信 ops 通知が {unsent} 件あります",
                    detail={"count": unsent},
                )
            )

    return findings
