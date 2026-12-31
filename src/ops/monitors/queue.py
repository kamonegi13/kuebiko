"""承認待ちキュー・未送信 ops 通知・翻訳/再取得滞留の M3 監視 (JB-16 / JB-17)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository

_PROPOSALS_WARN_COUNT = 10
_PROPOSALS_WARN_AGE_DAYS = 14
_TRANSLATE_GAVE_UP_FAILS = 3
_TRANSLATE_GAVE_UP_7D_WARN = 20
_PENDING_REFETCH_WARN_AGE_DAYS = 14
_PERMANENT_REFETCH_REASONS = (
    "paywall_suspected",
    "content_too_short",
    "http_error_404",
    "http_error_401",
    "http_error_410",
    "unsafe_url",
)


def _age_days(raw: object, now: datetime) -> int:
    if not raw:
        return 0
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return 0
    dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return max(0, (now - dt).days)


def check_queue(repo: RunHistoryRepository, now: datetime) -> list[Finding]:
    """承認待ち・未送信 ops 通知・翻訳打ち切り・再取得待ちの滞留を Finding で返す。"""
    findings: list[Finding] = []
    cutoff_24h = (now - timedelta(hours=24)).isoformat()
    cutoff_7d = (now - timedelta(days=7)).isoformat()
    perm_ph = ",".join("?" for _ in _PERMANENT_REFETCH_REASONS)

    with repo._connect() as conn:  # noqa: SLF001
        prop_row = conn.execute(
            "SELECT COUNT(*) AS n, MIN(created_at) AS oldest"
            " FROM actor_update_proposals WHERE status = 'pending'"
        ).fetchone()
        pending = int(prop_row["n"] or 0) if prop_row is not None else 0
        oldest_days = _age_days(prop_row["oldest"], now) if pending > 0 and prop_row else 0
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
            " WHERE sent = 0 AND COALESCE(expired_at, '') = ''"
            "   AND attempts < 5 AND importance IN ('high', 'medium') AND created_at < ?",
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

        # H4: 5 回失敗で再送対象外となった通知・直近 24h に退避された通知を 1 件へ集約発報
        abandoned_row = conn.execute(
            "SELECT COUNT(*) AS n FROM ops_notices"
            " WHERE sent = 0 AND importance IN ('high', 'medium')"
            "   AND ((COALESCE(expired_at, '') = '' AND attempts >= 5)"
            "        OR COALESCE(expired_at, '') >= ?)",
            (cutoff_24h,),
        ).fetchone()
        abandoned = int(abandoned_row["n"] or 0) if abandoned_row is not None else 0
        if abandoned > 0:
            findings.append(
                Finding(
                    key="notify.abandoned",
                    severity="warn",
                    title=f"再送上限到達・退避済の未達 ops 通知が {abandoned} 件あります",
                    detail={"count": abandoned},
                )
            )

        # JB-17: 翻訳打ち切り (7 日で 20 件以上)
        ta_row = conn.execute(
            "SELECT COUNT(*) AS total,"
            " SUM(CASE WHEN last_failed_at >= ? THEN 1 ELSE 0 END) AS count_7d"
            " FROM translate_attempts WHERE fail_count >= ?",
            (cutoff_7d, _TRANSLATE_GAVE_UP_FAILS),
        ).fetchone()
        ta_total = int(ta_row["total"] or 0) if ta_row is not None else 0
        ta_7d = int(ta_row["count_7d"] or 0) if ta_row is not None else 0
        if ta_7d >= _TRANSLATE_GAVE_UP_7D_WARN:
            findings.append(
                Finding(
                    key="queue.translate_gave_up",
                    severity="info",
                    title=f"翻訳打ち切りが 7 日で {ta_7d} 件 (累計 {ta_total} 件)",
                    detail={"count_7d": ta_7d, "total": ta_total},
                )
            )

        # JB-17: 本文再取得待ち (最古が 14 日超)
        rf_row = conn.execute(
            "SELECT COUNT(DISTINCT article_id) AS n, MIN(created_at) AS oldest FROM articles"
            " WHERE url IS NOT NULL AND url <> ''"
            " AND (feed_title IS NULL OR LOWER(feed_title) NOT IN ('grok', 'ransomware.live'))"
            " AND refetch_attempts < 3"
            " AND ((body IS NULL"
            " AND (body_source IS NULL OR body_source NOT IN ('blocked', 'none')))"
            f" OR (body_source = 'feed_summary' AND (extraction_failure_reason IS NULL"  # noqa: S608
            f" OR extraction_failure_reason NOT IN ({perm_ph}))))",
            _PERMANENT_REFETCH_REASONS,
        ).fetchone()
        rf_count = int(rf_row["n"] or 0) if rf_row is not None else 0
        rf_oldest = _age_days(rf_row["oldest"], now) if rf_count > 0 and rf_row else 0
        if rf_count > 0 and rf_oldest > _PENDING_REFETCH_WARN_AGE_DAYS:
            findings.append(
                Finding(
                    key="queue.pending_refetch",
                    severity="info",
                    title=f"本文再取得待ちが {rf_count} 件 (最古 {rf_oldest} 日前)",
                    detail={"count": rf_count, "oldest_days": rf_oldest},
                )
            )

    # Step A2 (1C / H1): 被害組織抽出の 3 時間超滞留を検知 (無音詰まり防止)
    from src.ui.services.victim_record_job import count_pending_victim_record_backlog

    vr_backlog = count_pending_victim_record_backlog(repo, older_than_hours=3, now=now)
    if vr_backlog >= 25:
        findings.append(
            Finding(
                key="queue.victim_record_backlog",
                severity="warn",
                title=f"被害組織レコード抽出が 3 時間超滞留 ({vr_backlog} 件)",
                detail={"backlog": vr_backlog},
            )
        )

    return findings
