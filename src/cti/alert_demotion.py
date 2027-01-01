"""alert / japan_watch channel の降格・未確認主張分離・重複クールダウン判定 (R1b + Step A4)。

- 法執行発表 (``law_enforcement_gate``): 常時有効 (``alert`` → ``watch``)。
- 修正済 ``claimed_only`` 降格・同一事象クールダウン (Step A4 / H2・C5):
  ``ALERT_DEMOTION_V2`` 旗 (``0|shadow|1``、既定 ``shadow``) で制御し、
  ``shadow`` 中は ``alert_demotion_v2_shadow`` ログに記録して毎日再現率を確認できる。
  ``vuln`` チャンネルには適用しない (脆弱性速報へ被害確認度を当てない)。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from src.cti.claimed_only_guard import enforce_claimed_only_routing
from src.cti.event_alert_cooldown import (
    AlertSnapshot,
    evaluate_same_event_cooldown,
    find_prior_alert_for_event,
)
from src.cti.law_enforcement_gate import has_law_enforcement_keyword
from src.logging_config import get_logger
from src.tools import env

if TYPE_CHECKING:
    from src.config_loader import AppConfig
    from src.storage.run_history import RunHistoryRepository
    from src.tools.discord_publisher import BriefingMessage

_log = get_logger(__name__)

#: 対象 channel。
ALERT_CHANNEL = "alert"
JAPAN_WATCH_CHANNEL = "japan_watch"
#: 降格先 channel (利用者決定: watch/日次で読む)。
DEMOTED_CHANNEL = "watch"
#: 旗名 (0=無効 / shadow=ログ記録のみ / 1=強制適用)
ALERT_DEMOTION_V2_ENV = "ALERT_DEMOTION_V2"

_JP_DIRECT: frozenset[str] = frozenset({"affected", "targeted", "direct", "jp_direct", "true"})


def alert_demotion_v2_mode() -> str:
    raw = env.flag(ALERT_DEMOTION_V2_ENV, "shadow").strip().lower()
    return raw if raw in ("0", "shadow", "1") else "shadow"


@dataclass(frozen=True)
class AlertDemotionResult:
    """降格・接頭辞付与の判定結果。``routing_reason``/log に使う。"""

    reason: str
    target_channel: str = DEMOTED_CHANNEL
    prefixed_title: str | None = None


def _extract_axes_and_routing(
    meta: Mapping[str, object],
) -> tuple[str, str, str, str, str]:
    """``(confirmation, exploitation, severity, severity_basis, jp)`` を安全に抽出する。"""
    axes = meta.get("_severity_axes")
    if not isinstance(axes, Mapping):
        axes = meta.get("severity_axes")
    conf = str(axes.get("confirmation") or "").strip().lower() if isinstance(axes, Mapping) else ""
    exploit = (
        str(axes.get("exploitation") or "").strip().lower() if isinstance(axes, Mapping) else ""
    )

    snap = meta.get("routing_snapshot")
    if isinstance(snap, Mapping):
        sev = str(snap.get("severity") or meta.get("routing_severity") or "")
        basis = str(snap.get("severity_basis") or meta.get("routing_severity_basis") or "").lower()
        jp = str(snap.get("jp") or meta.get("routing_jp") or "")
    else:
        sev = str(meta.get("routing_severity") or "")
        basis = str(meta.get("routing_severity_basis") or "").lower()
        jp = str(meta.get("routing_jp") or "")
    return conf, exploit, sev, basis, jp


async def maybe_demote_alert(
    msg: BriefingMessage,
    *,
    article_url: str,
    article_id: str,
    category: str,
    feed_title: str,
    published_at: datetime,
    embedding: tuple[str, list[float]] | None,
    config: AppConfig,
    dedup_repo: RunHistoryRepository | None,
    channel: str = ALERT_CHANNEL,
) -> AlertDemotionResult | None:
    """alert / japan_watch 候補の降格・未確認主張分離・クールダウン抑止を判定する。"""
    _ = (article_url, category, published_at, embedding, config)
    ch = (channel or ALERT_CHANNEL).strip().lower()

    # R1b: 法執行発表は alert のみ常時降格 (既存契約を維持)
    if ch == ALERT_CHANNEL and has_law_enforcement_keyword(msg.title or "", msg.summary or ""):
        return AlertDemotionResult("law_enforcement_announcement", target_channel=DEMOTED_CHANNEL)

    v2_mode = alert_demotion_v2_mode()
    if v2_mode == "0":
        return None

    meta = msg.metadata if isinstance(msg.metadata, Mapping) else {}
    conf, exploit, sev, basis, jp = _extract_axes_and_routing(meta)
    is_jp = (
        ch == JAPAN_WATCH_CHANNEL
        or jp.strip().lower() in _JP_DIRECT
        or str(meta.get("victim_country_iso") or "").strip().upper() == "JP"
    )

    candidate: AlertDemotionResult | None = None
    claimed = enforce_claimed_only_routing(
        channel=ch,
        title=msg.title or "",
        confirmation=conf,
        is_japan=is_jp,
        feed_title=feed_title,
    )
    if claimed.demoted or (
        claimed.reason == "claimed_only_prefixed" and claimed.title != msg.title
    ):
        candidate = AlertDemotionResult(
            reason=claimed.reason,
            target_channel=claimed.channel,
            prefixed_title=claimed.title,
        )

    effective_channel = candidate.target_channel if candidate is not None else ch
    if effective_channel in (ALERT_CHANNEL, JAPAN_WATCH_CHANNEL) and dedup_repo is not None:
        dedup_key = str(meta.get("dedup_key") or "").strip()
        now_utc = datetime.now(UTC)
        prior = find_prior_alert_for_event(
            dedup_repo,
            article_id=article_id,
            dedup_key=dedup_key,
            now=now_utc,
        )
        if prior is not None:
            curr = AlertSnapshot(
                severity=sev,
                is_kev="kev" in basis,
                confirmation=conf,
                exploitation=exploit,
                jp=jp,
            )
            dec = evaluate_same_event_cooldown(prior, curr, now=now_utc)
            if not dec.allow_push:
                candidate = AlertDemotionResult(
                    reason=dec.reason,
                    target_channel=DEMOTED_CHANNEL,
                    prefixed_title=candidate.prefixed_title if candidate is not None else None,
                )

    if candidate is None:
        return None
    if v2_mode == "shadow":
        _log.info(
            "alert_demotion_v2_shadow",
            article_id=article_id,
            channel=ch,
            would_target=candidate.target_channel,
            reason=candidate.reason,
            prefixed=candidate.prefixed_title is not None,
        )
        return None
    return candidate


__all__ = [
    "ALERT_CHANNEL",
    "ALERT_DEMOTION_V2_ENV",
    "DEMOTED_CHANNEL",
    "JAPAN_WATCH_CHANNEL",
    "AlertDemotionResult",
    "alert_demotion_v2_mode",
    "maybe_demote_alert",
]
