"""収集系の M3 監視 (chain_gap / rss_gap / zero_summaries)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository


def _as_utc(raw: object) -> datetime:
    dt = raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw))
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def check_collect(repo: RunHistoryRepository, now: datetime) -> list[Finding]:
    """収集の空白・毎時チェーン欠落・48h 要約ゼロ継続を Finding で返す。"""
    from src.ui.services.collection_gap_watch import (
        GAP_WARN_HOURS,
        RECENT_HOURS,
        max_gap_hours,
    )
    from src.ui.services.collection_gap_watch import (
        JOB_ID as COLLECT_JOB_ID,
    )
    from src.ui.services.source_health import (
        _CHAIN_GAP_WINDOW_HOURS,
        _CHAIN_JOB_ID,
        detect_chain_gaps,
    )
    from src.ui.services.zero_output_watch import (
        BASELINE_DAYS,
        WINDOW_HOURS,
        RunTotals,
        detect_zero_output,
    )

    findings: list[Finding] = []
    jst = timedelta(hours=9)

    # 1. collect.chain_gap:<chain>
    since_chain = (now - timedelta(hours=_CHAIN_GAP_WINDOW_HOURS)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            "SELECT ran_at FROM job_run_log WHERE job_id = ? AND ran_at >= ?",
            (_CHAIN_JOB_ID, since_chain),
        ).fetchall()
    chain_runs = [_as_utc(r["ran_at"]) for r in rows]
    gaps = detect_chain_gaps(chain_runs, now=now)
    if gaps:
        a, b = max(gaps, key=lambda pair: pair[1] - pair[0])
        hours = round((b - a).total_seconds() / 3600, 1)
        findings.append(
            Finding(
                key=f"collect.chain_gap:{_CHAIN_JOB_ID}",
                severity="warn",
                title=(
                    f"毎時チェーン欠落 ({_CHAIN_JOB_ID}): "
                    f"{(a + jst):%H:%M}→{(b + jst):%H:%M} ({hours:.0f}h)"
                ),
                detail={
                    "from": a.isoformat(),
                    "to": b.isoformat(),
                    "hours": hours,
                },
            )
        )

    # 2. collect.rss_gap (24h 内に 3h 以上の空白)
    since_recent = (now - timedelta(hours=RECENT_HOURS)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        gap_rows = conn.execute(
            "SELECT ran_at FROM job_run_log WHERE job_id = ? AND ran_at >= ?",
            (COLLECT_JOB_ID, since_recent),
        ).fetchall()
    recent_runs = [_as_utc(r["ran_at"]) for r in gap_rows]
    recent_gap = max_gap_hours(recent_runs, start=now - timedelta(hours=RECENT_HOURS), end=now)
    if recent_gap >= GAP_WARN_HOURS:
        findings.append(
            Finding(
                key="collect.rss_gap",
                severity="warn",
                title=f"収集の空白: 直近 24h 最大 {recent_gap}h",
                detail={"hours": recent_gap},
            )
        )

    # 3. collect.zero_summaries:<pipeline>
    since_zero = (now - timedelta(hours=WINDOW_HOURS) - timedelta(days=BASELINE_DAYS)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        run_rows = conn.execute(
            "SELECT pipeline, started_at, status, total_fetched, summarized"
            " FROM runs WHERE started_at >= ?",
            (since_zero,),
        ).fetchall()
    totals = [
        RunTotals(
            pipeline=str(r["pipeline"]),
            started_at=_as_utc(r["started_at"]),
            status=str(r["status"]),
            total_fetched=int(r["total_fetched"] or 0),
            summarized=int(r["summarized"] or 0),
        )
        for r in run_rows
    ]
    for hit in detect_zero_output(totals, now=now):
        findings.append(
            Finding(
                key=f"collect.zero_summaries:{hit.pipeline}",
                severity="critical",
                title=(
                    f"{WINDOW_HOURS}h 要約 0 件継続: {hit.pipeline} "
                    f"(取得 {hit.fetched} / 失敗 {hit.failed})"
                ),
                detail={
                    "pipeline": hit.pipeline,
                    "fetched": hit.fetched,
                    "failed": hit.failed,
                },
            )
        )

    return findings
