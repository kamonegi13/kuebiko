"""健全性の所見 (M3) から heartbeat 文面および 7 日超の段上げ通知を組み立てる。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Literal

from src.ops.findings import ESCALATE_AFTER_DAYS, SEVERITY_RANK, FindingRecord

MAX_ONGOING_LINES = 15

_SEV_MARK = {
    "critical": "🔴",
    "warn": "⚠️",
    "info": "ℹ️",
}


def is_heartbeat_excluded(key: str) -> bool:
    """host.* / backup.* はホスト側が通知するため heartbeat・段上げから外す。

    ただし ``host.webhook_missing`` だけは Discord 不達時の要となるため対象に含める。
    """
    if key == "host.webhook_missing":
        return False
    return key.startswith("host.") or key.startswith("backup.")


def render(
    findings_open: Sequence[FindingRecord],
    findings_resolved_24h: Sequence[FindingRecord],
    *,
    fact_line: str,
    now: datetime | None = None,
) -> tuple[str, str, Literal["low", "medium", "high"]]:
    """所見一覧から heartbeat の (title, body, importance) を返す。"""
    now_dt = datetime.now(UTC) if now is None else now.astimezone(UTC)
    visible_open = [f for f in findings_open if not is_heartbeat_excluded(f.key)]
    visible_resolved = [
        f
        for f in findings_resolved_24h
        if not is_heartbeat_excluded(f.key)
        and f.resolved_at is not None
        and now_dt - f.resolved_at <= timedelta(hours=24)
    ]

    acked = [f for f in visible_open if f.is_acked(now_dt)]
    unacked = [f for f in visible_open if not f.is_acked(now_dt)]

    cutoff_new = now_dt - timedelta(hours=24)
    new_items = sorted(
        [f for f in unacked if f.first_seen >= cutoff_new],
        key=lambda f: (SEVERITY_RANK[f.severity], f.first_seen, f.key),
    )
    # info は未解消の欄に出さない (M3 仕様)
    ongoing_items = sorted(
        [f for f in unacked if f.first_seen < cutoff_new and f.severity != "info"],
        key=lambda f: (f.first_seen, SEVERITY_RANK[f.severity], f.key),
    )

    lines: list[str] = [fact_line]

    if new_items:
        lines.append("")
        lines.append(f"🆕 新規 ({len(new_items)} 件)")
        for f in new_items:
            lines.append(f"- {_SEV_MARK[f.severity]} {f.title}")

    if ongoing_items:
        lines.append("")
        lines.append(f"⏳ 未解消 ({len(ongoing_items)} 件)")
        for f in ongoing_items[:MAX_ONGOING_LINES]:
            days = max(1, f.age_days(now_dt))
            lines.append(f"- {_SEV_MARK[f.severity]} {f.title} ({days} 日目)")
        if len(ongoing_items) > MAX_ONGOING_LINES:
            lines.append(f"- ほか {len(ongoing_items) - MAX_ONGOING_LINES} 件")

    if visible_resolved:
        lines.append("")
        lines.append(f"✅ 解消 ({len(visible_resolved)} 件)")
        for f in visible_resolved[:10]:
            lines.append(f"- {f.title}")
        if len(visible_resolved) > 10:
            lines.append(f"- ほか {len(visible_resolved) - 10} 件")

    if acked:
        lines.append("")
        lines.append(f"確認済み {len(acked)} 件")

    has_critical = any(f.severity == "critical" for f in unacked)
    has_warn = any(f.severity == "warn" for f in unacked)
    if has_critical:
        importance: Literal["low", "medium", "high"] = "high"
        title = "🔴 日次ヘルスレポート (要対応)"
    elif has_warn:
        importance = "medium"
        title = "⚠️ 日次ヘルスレポート (注意)"
    else:
        importance = "low"
        title = "🟢 日次ヘルスレポート (正常)"

    return title, "\n".join(lines), importance


def select_escalations(
    findings_open: Sequence[FindingRecord],
    *,
    now: datetime | None = None,
    after_days: int = ESCALATE_AFTER_DAYS,
) -> list[FindingRecord]:
    """7 日以上未解消・未確認かつ前回段上げから 7 日以上経った warn/critical 所見を選ぶ。"""
    now_dt = datetime.now(UTC) if now is None else now.astimezone(UTC)
    age_threshold = timedelta(days=after_days)
    out: list[FindingRecord] = []
    for f in findings_open:
        if is_heartbeat_excluded(f.key):
            continue
        if f.severity not in ("warn", "critical"):
            continue
        if f.is_acked(now_dt):
            continue
        if now_dt - f.first_seen < age_threshold:
            continue
        if f.last_escalated_at is not None and now_dt - f.last_escalated_at < age_threshold:
            continue
        out.append(f)
    return sorted(out, key=lambda f: (SEVERITY_RANK[f.severity], f.first_seen, f.key))


def render_escalation(
    items: Sequence[FindingRecord],
    *,
    now: datetime | None = None,
) -> tuple[str, str, Literal["medium", "high"]]:
    """7 日超の段上げ通知 (別 1 通) の (title, body, importance) を返す。"""
    now_dt = datetime.now(UTC) if now is None else now.astimezone(UTC)
    lines = [f"未確認のまま {ESCALATE_AFTER_DAYS} 日以上続いている所見が {len(items)} 件あります:"]
    for f in items:
        days = max(ESCALATE_AFTER_DAYS, f.age_days(now_dt))
        lines.append(f"- {_SEV_MARK[f.severity]} {f.title} ({days} 日目) [{f.key}]")
    importance: Literal["medium", "high"] = (
        "high" if any(f.severity == "critical" for f in items) else "medium"
    )
    return "未解消の所見 (7 日超)", "\n".join(lines), importance
