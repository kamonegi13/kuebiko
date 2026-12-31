"""同一事象の重複速報抑止 & 重大変化ゲート (Phase 1 緊急是正: 重複通知率 20.3% → <=2%)。

Phase 0-05a 実測により、同一 ``event_item`` に対する重複速報が
``#alert 19.96%`` / ``#japan_watch 11.35%`` / ``#vuln 30.56%`` 発生していることが判明。

本モジュールは、クールダウン窓 (既定 72h) 内に同一事象 (``event_item`` または ``dedup_key``) が
すでに同系統の速報チャンネルへ投稿済の場合、以下の「重大変化」が 1 つ以上あるときだけ
追報を許可し、それ以外は Web UI の事象カード統合のみ (Discord push 抑止) に降格する:

1. 深刻度エスカレーション (``S1/S2 → S3``)
2. CISA KEV 新規追加 (前回投稿時は非 KEV → 今回 KEV 該当)
3. 確認度格上げ (``claimed_only / possible → confirmed``)
4. 日本影響の新規判明 (前回は非日本 → 今回 ``jp ∈ {affected, targeted}``)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

DEFAULT_COOLDOWN_HOURS = 72
_SEV_RANK: dict[str, int] = {"S1": 1, "S2": 2, "S3": 3}
_JP_DIRECT: frozenset[str] = frozenset({"affected", "targeted"})


@dataclass(frozen=True)
class AlertSnapshot:
    """比較対象の速報スナップショット (前回投稿 vs 今回候補)。"""

    severity: str = ""
    is_kev: bool = False
    confirmation: str = ""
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
    prior_conf = prior.confirmation.strip().lower()
    curr_conf = current.confirmation.strip().lower()
    if curr_conf == "confirmed" and prior_conf != "confirmed":
        changes.append(f"confirmation_up:{prior_conf or 'unknown'}->confirmed")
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


def find_prior_alert_for_event(
    repo: Any,
    *,
    article_id: str,
    dedup_key: str,
    channel: str = "alert",
    now: datetime | None = None,
    cooldown_hours: int = DEFAULT_COOLDOWN_HOURS,
) -> AlertSnapshot | None:
    """同一事象 (``event_item`` または ``dedup_key``) の直近速報投稿を DB から検索する。"""
    if repo is None:
        return None
    at = now or datetime.now(UTC)
    since_iso = (at - timedelta(hours=cooldown_hours)).isoformat()

    with repo._connect() as conn:  # noqa: SLF001
        row = None
        if dedup_key:
            row = conn.execute(
                "SELECT article_id, routing_severity, routing_severity_basis, "
                "       routing_jp, created_at "
                "FROM articles "
                "WHERE status = 'posted' AND posted_channel = ? "
                "  AND dedup_key = ? AND article_id != ? AND created_at >= ? "
                "ORDER BY created_at DESC LIMIT 1",
                (channel, dedup_key, article_id, since_iso),
            ).fetchone()
        if row is None and article_id:
            row = conn.execute(
                "SELECT a.article_id, a.routing_severity, a.routing_severity_basis, "
                "       a.routing_jp, a.created_at "
                "FROM event_item_members m1 "
                "JOIN event_item_members m2 ON m2.item_id = m1.item_id "
                "JOIN articles a ON a.article_id = m2.article_id "
                "WHERE m1.article_id = ? AND m2.article_id != ? "
                "  AND a.status = 'posted' AND a.posted_channel = ? AND a.created_at >= ? "
                "ORDER BY a.created_at DESC LIMIT 1",
                (article_id, article_id, channel, since_iso),
            ).fetchone()
        if row is None:
            return None
        basis = str(row["routing_severity_basis"] or "").lower()
        return AlertSnapshot(
            severity=str(row["routing_severity"] or ""),
            is_kev="kev" in basis,
            confirmation="confirmed",
            jp=str(row["routing_jp"] or ""),
            posted_at=_parse_ts(row["created_at"]),
        )


__all__ = [
    "DEFAULT_COOLDOWN_HOURS",
    "AlertSnapshot",
    "CooldownDecision",
    "detect_material_changes",
    "evaluate_same_event_cooldown",
    "find_prior_alert_for_event",
]
