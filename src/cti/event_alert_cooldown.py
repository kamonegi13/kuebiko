"""同一事象の重複速報抑止 & 重大変化ゲート (Phase 1 / Step A4 C5 改訂)。

クールダウン窓 (既定 72h) 内に同一事象 (``event_item`` または ``dedup_key`` — CVE 単独一致
では抑止しない) がすでに速報系チャンネル (``alert`` / ``japan_watch`` / ``watch``) へ
投稿済の場合、以下の「重大変化」が 1 つ以上あるときだけ追報を許可する:

1. 深刻度エスカレーション (``S1/S2 → S3``)
2. CISA KEV 新規追加 (前回投稿時は非 KEV → 今回 KEV 該当)
3. 悪用状況の上昇 (例: ``poc → in_the_wild``、PoC 公開→翌日実悪用の続報を抑止しない)
4. 確認度格上げ (``claimed_only / possible → confirmed``。``unknown → confirmed`` は
   大量再送を防ぐため既定では昇格扱いしない)
5. 日本影響の新規判明 (前回は非日本 → 今回 ``jp ∈ {affected, targeted}``)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from src.cti.claimed_only_guard import CLAIMED_ONLY_PREFIX

DEFAULT_COOLDOWN_HOURS = 72
DEFAULT_HISTORY_CHANNELS: tuple[str, ...] = ("alert", "japan_watch", "watch")

_SEV_RANK: dict[str, int] = {"S1": 1, "S2": 2, "S3": 3}
_EXPLOIT_RANK: dict[str, int] = {
    "none": 0,
    "unknown": 0,
    "theoretical": 1,
    "poc": 2,
    "in_the_wild": 3,
}
_UPGRADABLE_PRIOR_CONF: frozenset[str] = frozenset({"claimed_only", "claimed", "possible"})
_JP_DIRECT: frozenset[str] = frozenset({"affected", "targeted"})


@dataclass(frozen=True)
class AlertSnapshot:
    """比較対象の速報スナップショット (前回投稿 vs 今回候補)。"""

    severity: str = ""
    is_kev: bool = False
    confirmation: str = ""
    exploitation: str = ""
    jp: str = ""
    posted_at: datetime | None = None


@dataclass(frozen=True)
class CooldownDecision:
    """同一事象クールダウン判定結果。"""

    allow_push: bool
    reason: str
    material_changes: tuple[str, ...] = ()


def detect_material_changes(prior: AlertSnapshot, current: AlertSnapshot) -> tuple[str, ...]:
    """前回投稿と今回候補を比べ、追報に値する重大変化のリストを返す。"""
    changes: list[str] = []
    if _SEV_RANK.get(current.severity.upper(), 0) > _SEV_RANK.get(prior.severity.upper(), 0):
        changes.append(f"severity_up:{prior.severity or 'none'}->{current.severity}")
    if current.is_kev and not prior.is_kev:
        changes.append("kev_added")
    prior_exp = prior.exploitation.strip().lower()
    curr_exp = current.exploitation.strip().lower()
    if _EXPLOIT_RANK.get(curr_exp, 0) > _EXPLOIT_RANK.get(prior_exp, 0):
        changes.append(f"exploitation_up:{prior_exp or 'none'}->{curr_exp}")
    prior_conf = prior.confirmation.strip().lower()
    curr_conf = current.confirmation.strip().lower()
    # C5: unknown/空 → confirmed は過去行の軸未記録で大量再送となるため昇格扱いしない
    if curr_conf == "confirmed" and prior_conf in _UPGRADABLE_PRIOR_CONF:
        changes.append(f"confirmation_up:{prior_conf}->confirmed")
    prior_jp = prior.jp.strip().lower()
    curr_jp = current.jp.strip().lower()
    if curr_jp in _JP_DIRECT and prior_jp not in _JP_DIRECT:
        changes.append(f"jp_direct:{prior_jp or 'none'}->{curr_jp}")
    return tuple(changes)


def evaluate_same_event_cooldown(
    prior: AlertSnapshot | None,
    current: AlertSnapshot,
    *,
    now: datetime,
    cooldown_hours: int = DEFAULT_COOLDOWN_HOURS,
) -> CooldownDecision:
    """同一事象の追報可否を判定する純粋関数。"""
    if prior is None:
        return CooldownDecision(allow_push=True, reason="first_alert_for_event")
    if prior.posted_at is not None and (now - prior.posted_at) >= timedelta(hours=cooldown_hours):
        return CooldownDecision(allow_push=True, reason="cooldown_expired")
    changes = detect_material_changes(prior, current)
    if changes:
        return CooldownDecision(
            allow_push=True,
            reason="material_change:" + ",".join(changes),
            material_changes=changes,
        )
    return CooldownDecision(allow_push=False, reason="same_event_cooldown_suppressed")


def _parse_ts(raw: object) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    s = str(raw or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _infer_prior_confirmation(row: Any) -> str:
    """過去行の実確認度を article_severity_axes → feed/title の順で復元する (C5)。"""
    ax_conf = str(row["ax_confirmation"] or "").strip().lower()
    if ax_conf:
        return ax_conf
    ft = str(row["feed_title"] or "").strip().lower()
    title = str(row["title"] or "").strip()
    if ft == "ransomware.live" or title.startswith(CLAIMED_ONLY_PREFIX):
        return "claimed_only"
    return ""


def find_prior_alert_for_event(
    repo: Any,
    *,
    article_id: str,
    dedup_key: str,
    channel: str | None = None,
    channels: Sequence[str] = DEFAULT_HISTORY_CHANNELS,
    now: datetime | None = None,
    cooldown_hours: int = DEFAULT_COOLDOWN_HOURS,
) -> AlertSnapshot | None:
    """同一事象の直近通知履歴を全対象チャンネルから検索する。"""
    if repo is None:
        return None
    at = now or datetime.now(UTC)
    since_iso = (at - timedelta(hours=cooldown_hours)).isoformat()
    target_channels = tuple(dict.fromkeys((*channels, channel))) if channel else tuple(channels)
    if not target_channels:
        return None
    ch_ph = ",".join("?" for _ in target_channels)

    with repo._connect() as conn:  # noqa: SLF001
        row = None
        if dedup_key:
            row = conn.execute(
                "SELECT a.article_id, a.title, a.feed_title, a.routing_severity, "  # noqa: S608
                "       a.routing_severity_basis, a.routing_jp, a.created_at, "
                "       s.confirmation AS ax_confirmation, s.exploitation AS ax_exploitation "
                "FROM articles a "
                "LEFT JOIN article_severity_axes s ON s.article_id = a.article_id "
                f"WHERE a.status = 'posted' AND a.posted_channel IN ({ch_ph}) "
                "  AND a.dedup_key = ? AND a.article_id != ? AND a.created_at >= ? "
                "ORDER BY a.created_at DESC LIMIT 1",
                (*target_channels, dedup_key, article_id, since_iso),
            ).fetchone()
        if row is None and article_id:
            row = conn.execute(
                "SELECT a.article_id, a.title, a.feed_title, a.routing_severity, "  # noqa: S608
                "       a.routing_severity_basis, a.routing_jp, a.created_at, "
                "       s.confirmation AS ax_confirmation, s.exploitation AS ax_exploitation "
                "FROM event_item_members m1 "
                "JOIN event_item_members m2 ON m2.item_id = m1.item_id "
                "JOIN articles a ON a.article_id = m2.article_id "
                "LEFT JOIN article_severity_axes s ON s.article_id = a.article_id "
                "WHERE m1.article_id = ? AND m2.article_id != ? "
                f"  AND a.status = 'posted' AND a.posted_channel IN ({ch_ph}) "
                "  AND a.created_at >= ? "
                "ORDER BY a.created_at DESC LIMIT 1",
                (article_id, article_id, *target_channels, since_iso),
            ).fetchone()
        if row is None:
            return None
        basis = str(row["routing_severity_basis"] or "").lower()
        return AlertSnapshot(
            severity=str(row["routing_severity"] or ""),
            is_kev="kev" in basis,
            confirmation=_infer_prior_confirmation(row),
            exploitation=str(row["ax_exploitation"] or "").strip().lower(),
            jp=str(row["routing_jp"] or ""),
            posted_at=_parse_ts(row["created_at"]),
        )


__all__ = [
    "DEFAULT_COOLDOWN_HOURS",
    "DEFAULT_HISTORY_CHANNELS",
    "AlertSnapshot",
    "CooldownDecision",
    "detect_material_changes",
    "evaluate_same_event_cooldown",
    "find_prior_alert_for_event",
]
