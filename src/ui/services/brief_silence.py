"""朝夕の日次ブリーフの沈黙検知 (BRIEF-SILENCE)。

fill-rate 監査から ``daily_brief_discord_text`` を外した (母集団の欠陥) ため、
「ブリーフの Discord 投稿が丸ごと止まった」ことを別の経路で知る必要がある。
日次 heartbeat に 1 行足す (heartbeat は 1 日 1 回なので通知も 1 日 1 回に収まる)。

発火条件: 有効な cron ジョブ (morning-brief / evening-brief) について、直近で
``予定時刻 + 猶予`` を過ぎた回に、予定時刻以降に保存された本文つき
(``discord_text`` が空でない) の ``daily_briefs`` 行が無い。予定時刻の SSoT は
job_registry (DB の schedule override 込み)。無効なジョブ・cron でないジョブは対象外。
dry-run は ``daily_briefs`` に書かないので、保存記録だけを見るこの検査には影響しない。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

from src.logging_config import get_logger
from src.scheduler.job_registry import JobDef

_log = get_logger(__name__)

#: 予定時刻からこの時間が過ぎても保存が無ければ「止まった」とみなす
BRIEF_SILENCE_GRACE_HOURS = 2
#: ブリーフの cron は JST で宣言されている (スケジューラの TZ=Asia/Tokyo)
_JST = timezone(timedelta(hours=9))
#: (ジョブ id, daily_briefs.slot, 表示名)
_SLOTS: tuple[tuple[str, str, str], ...] = (
    ("morning-brief", "morning", "朝"),
    ("evening-brief", "evening", "夕"),
)
#: 直近の予定回を遡る日数 (cron は 1 日 1 回なので 2 日で十分)
_LOOKBACK_DAYS = 2
_RECENT_BRIEFS_LIMIT = 20


@dataclass(frozen=True)
class BriefRecord:
    """保存済みブリーフの最小情報。"""

    slot: str
    generated_at: datetime
    has_text: bool


@dataclass(frozen=True)
class MissingBrief:
    """予定時刻 + 猶予を過ぎても保存が無かったブリーフ。"""

    slot: str
    label: str
    scheduled_at: datetime


def _latest_due(job: JobDef, *, now: datetime, grace: timedelta) -> datetime | None:
    """猶予を過ぎた直近の予定時刻 (UTC)。cron でない/時刻未定義なら None。"""
    if job.schedule_type != "cron" or job.hour is None:
        return None
    now_jst = now.astimezone(_JST)
    for back in range(_LOOKBACK_DAYS + 1):
        day = now_jst - timedelta(days=back)
        at = day.replace(hour=job.hour, minute=job.minute or 0, second=0, microsecond=0)
        if at + grace <= now_jst:
            return at.astimezone(UTC)
    return None


def detect_missing_briefs(
    jobs: Sequence[JobDef],
    briefs: Sequence[BriefRecord],
    *,
    now: datetime,
    grace_hours: int = BRIEF_SILENCE_GRACE_HOURS,
) -> list[MissingBrief]:
    """朝夕それぞれの直近の予定回に本文つきブリーフが無いものを返す (純粋関数)。"""
    by_id = {j.id: j for j in jobs}
    grace = timedelta(hours=grace_hours)
    missing: list[MissingBrief] = []
    for job_id, slot, label in _SLOTS:
        job = by_id.get(job_id)
        if job is None or not job.enabled:
            continue
        due = _latest_due(job, now=now, grace=grace)
        if due is None:
            continue
        saved = any(b.slot == slot and b.has_text and b.generated_at >= due for b in briefs)
        if not saved:
            missing.append(MissingBrief(slot=slot, label=label, scheduled_at=due))
    return missing


def _load_jobs() -> list[JobDef]:
    from src.scheduler.job_registry import load_jobs

    return load_jobs()


def _load_briefs(since: datetime, repo: object | None = None) -> list[BriefRecord]:
    from src.storage.run_history import RunHistoryRepository

    store = repo if repo is not None else RunHistoryRepository()
    out: list[BriefRecord] = []
    for row in store.list_daily_briefs(limit=_RECENT_BRIEFS_LIMIT):  # type: ignore[attr-defined]
        raw = str(row.get("generated_at") or "")
        if not raw:
            continue
        at = datetime.fromisoformat(raw)
        at = at if at.tzinfo else at.replace(tzinfo=UTC)
        if at < since:
            continue
        out.append(
            BriefRecord(
                slot=str(row.get("slot") or ""),
                generated_at=at,
                has_text=bool(str(row.get("discord_text") or "").strip()),
            )
        )
    return out


def check_brief_silence(repo: object, now: datetime) -> list[object]:
    """M3 監視: 未投稿の日次ブリーフを `brief.missing:<slot>` (critical) で返す。"""
    from src.ops.findings import Finding

    since = now - timedelta(days=_LOOKBACK_DAYS + 1)
    missing = detect_missing_briefs(_load_jobs(), _load_briefs(since, repo=repo), now=now)
    return [
        Finding(
            key=f"brief.missing:{m.slot}",
            severity="critical",
            title=(
                f"日次ブリーフ未投稿: {m.label} "
                f"(予定 {m.scheduled_at.astimezone(_JST):%m/%d %H:%M} JST)"
            ),
            detail={"scheduled_at": m.scheduled_at.isoformat()},
        )
        for m in missing
    ]


def build_brief_silence_line(*, now: datetime | None = None) -> str | None:
    """heartbeat 用の 1 行。異常なし・読み込み失敗は None (heartbeat を止めない)。"""
    try:
        at = now or datetime.now(UTC)
        since = at - timedelta(days=_LOOKBACK_DAYS + 1)
        missing = detect_missing_briefs(_load_jobs(), _load_briefs(since), now=at)
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を止めない
        _log.warning("brief_silence_line_failed", error=type(e).__name__)
        return None
    if not missing:
        return None
    frags = [f"{m.label} (予定 {m.scheduled_at.astimezone(_JST):%m/%d %H:%M} JST)" for m in missing]
    return "⚠️日次ブリーフ未投稿: " + ", ".join(frags)
