"""定期ジョブ・チェーン段の健全性 M3 監視 (JB-20 / jobs.*)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.ops.findings import Finding
from src.ops.maintenance_pause import active_pause
from src.scheduler.job_registry import JobDef, load_jobs
from src.storage.run_history import RunHistoryRepository

#: 毎時段・interval ジョブが「良い実行」無しで許容される上限時間 (重い帯 5h + 余裕)
STALE_HOURS = 8
_GOOD_OUTCOMES = ("ok", "empty", "degraded")


def _as_utc(raw: object) -> datetime | None:
    if not raw:
        return None
    try:
        dt = raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _stale_targets(jobs: list[JobDef]) -> list[tuple[str, str, float]]:
    """(job_id, title, expected_hours) の一覧を返す (有効な interval + 有効チェーンの段)。"""
    by_id = {j.id: j for j in jobs}
    targets: dict[str, tuple[str, float]] = {}
    for j in jobs:
        if not j.enabled:
            continue
        if j.kind == "chain":
            for sid in j.steps:
                sd = by_id.get(sid)
                targets[sid] = (sd.title if sd else sid, float(STALE_HOURS))
        elif j.schedule_type == "interval" and j.interval_minutes:
            exp = (
                3.0 * (j.interval_minutes / 60.0)
                if j.interval_minutes >= 1440
                else float(STALE_HOURS)
            )
            targets[j.id] = (j.title, exp)
    return [(jid, title, exp) for jid, (title, exp) in sorted(targets.items())]


def check_jobs(
    repo: RunHistoryRepository,
    now: datetime,
    *,
    jobs: list[JobDef] | None = None,
) -> list[Finding] | None:
    """ジョブの失敗・連続 degraded・復旧断念・8h 停滞を Finding で返す (JB-20)。

    保守停止 (``maintenance_pause``) 中は判定を保留し ``None`` を返す。
    """
    if active_pause(now=now) is not None:
        return None

    all_jobs = load_jobs() if jobs is None else jobs
    enabled_ids = {j.id for j in all_jobs if j.enabled}
    for j in all_jobs:
        if j.enabled and j.kind == "chain":
            enabled_ids.update(j.steps)

    findings: list[Finding] = []
    with repo._connect() as conn:  # noqa: SLF001
        # 1. jobs.failed:<job_id>
        last_rows = conn.execute(
            "SELECT job_id, outcome, reason FROM job_last_run WHERE outcome = 'failed'"
        ).fetchall()
        for r in last_rows:
            jid = str(r["job_id"])
            if jid not in enabled_ids:
                continue
            reason = str(r["reason"] or "")
            findings.append(
                Finding(
                    key=f"jobs.failed:{jid}",
                    severity="warn",
                    title=f"ジョブ失敗: {jid}" + (f" ({reason[:80]})" if reason else ""),
                    detail={"reason": reason[:200]},
                )
            )

        # 2. jobs.degraded:<job_id> (直近 3 回が全部 degraded)
        for jid in sorted(enabled_ids):
            recent3 = conn.execute(
                "SELECT outcome, reason FROM job_run_log"
                " WHERE job_id = ? AND outcome IS NOT NULL"
                " ORDER BY ran_at DESC, id DESC LIMIT 3",
                (jid,),
            ).fetchall()
            if len(recent3) == 3 and all(str(x["outcome"]) == "degraded" for x in recent3):
                reason = str(recent3[0]["reason"] or "")
                findings.append(
                    Finding(
                        key=f"jobs.degraded:{jid}",
                        severity="info",
                        title=f"ジョブ連続一部失敗 (3 回): {jid}",
                        detail={"reason": reason[:200]},
                    )
                )

        # 3. jobs.recovery_gave_up:<job_id>
        from src.scheduler import job_recovery

        for jid, attempts in sorted(job_recovery._attempts.items()):  # noqa: SLF001
            recent_attempts = [t for t in attempts if now - t < job_recovery.ATTEMPT_DECAY]
            if len(recent_attempts) >= job_recovery.RECOVERY_MAX_ATTEMPTS:
                findings.append(
                    Finding(
                        key=f"jobs.recovery_gave_up:{jid}",
                        severity="critical",
                        title=f"自動復旧を断念: {jid} ({len(recent_attempts)} 回失敗)",
                        detail={"attempts": len(recent_attempts)},
                    )
                )

        # 4. jobs.stale:<job_id> (M2 列が STALE_HOURS 分たまってから判定)
        min_row = conn.execute(
            "SELECT MIN(ran_at) AS first_at FROM job_run_log WHERE outcome IS NOT NULL"
        ).fetchone()
        first_at = _as_utc(min_row["first_at"]) if min_row is not None else None
        if first_at is not None and now - first_at >= timedelta(hours=STALE_HOURS):
            marks = ", ".join("?" for _ in _GOOD_OUTCOMES)
            for jid, title, exp_hours in _stale_targets(all_jobs):
                good_row = conn.execute(
                    f"SELECT MAX(ran_at) AS last_good FROM job_run_log"  # noqa: S608
                    f" WHERE job_id = ? AND outcome IN ({marks})",
                    (jid, *_GOOD_OUTCOMES),
                ).fetchone()
                last_good = _as_utc(good_row["last_good"]) if good_row is not None else None
                if last_good is None or now - last_good > timedelta(hours=exp_hours):
                    findings.append(
                        Finding(
                            key=f"jobs.stale:{jid}",
                            severity="warn",
                            title=f"ジョブ停滞 ({int(exp_hours)}h 超): {title} ({jid})",
                            detail={
                                "last_good_at": last_good.isoformat() if last_good else "",
                                "expected": f"{int(exp_hours)}h",
                            },
                        )
                    )

    return findings
