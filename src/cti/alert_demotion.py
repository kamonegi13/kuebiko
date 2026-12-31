"""alert channel の降格判定 (R1b、2026-10-11)。

利用者決定 (10-11): 当局 (警察・検察等) による摘発・無力化・起訴・押収・逮捕・制裁指定の発表は
alert にしない (``src.cti.law_enforcement_gate``)。

``orchestrator.py`` の投稿ループから 1 回の非同期呼出で済ませるための薄い層。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from src.cti.claimed_only_guard import is_claimed_only
from src.cti.event_alert_cooldown import (
    AlertSnapshot,
    evaluate_same_event_cooldown,
    find_prior_alert_for_event,
)
from src.cti.law_enforcement_gate import has_law_enforcement_keyword

if TYPE_CHECKING:
    from src.config_loader import AppConfig
    from src.storage.run_history import RunHistoryRepository
    from src.tools.discord_publisher import BriefingMessage

#: 対象 channel。
ALERT_CHANNEL = "alert"
#: 降格先 channel (利用者決定: watch/日次で読む)。
DEMOTED_CHANNEL = "watch"


@dataclass(frozen=True)
class AlertDemotionResult:
    """降格理由。``routing_reason``/log に使う。"""

    reason: str  # "law_enforcement_announcement"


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
) -> AlertDemotionResult | None:
    """alert 候補を watch へ降格すべきか判定する (法執行発表の語条件のみ)。"""
    # 語の条件だけで判定する。logprob の判定 (退役済みの alert_law_enforcement_judge、P0-05) は
    # 校正 (185 件、2026-10-11) で s23i・gemma4:26b とも P(はい) がほぼ全件 0.5 超 —
    # 本番に使うと alert のほぼ全件が降格する。語の条件は精度 10/11・回収 10/10
    if has_law_enforcement_keyword(msg.title or "", msg.summary or ""):
        return AlertDemotionResult("law_enforcement_announcement")

    meta = msg.metadata if isinstance(msg.metadata, Mapping) else {}
    axes = meta.get("severity_axes")
    conf = str(axes.get("confirmation") or "") if isinstance(axes, Mapping) else ""
    if is_claimed_only(confirmation=conf, feed_title=feed_title):
        return AlertDemotionResult("claimed_only_alert_forbidden")

    if dedup_repo is not None:
        dedup_key = str(meta.get("dedup_key") or "").strip()
        prior = find_prior_alert_for_event(
            dedup_repo,
            article_id=article_id,
            dedup_key=dedup_key,
            channel=ALERT_CHANNEL,
            now=datetime.now(UTC),
        )
        if prior is not None:
            basis = str(meta.get("routing_severity_basis") or "").lower()
            curr = AlertSnapshot(
                severity=str(meta.get("routing_severity") or ""),
                is_kev="kev" in basis,
                confirmation=conf or "confirmed",
                jp=str(meta.get("routing_jp") or ""),
            )
            dec = evaluate_same_event_cooldown(prior, curr, now=datetime.now(UTC))
            if not dec.allow_push:
                return AlertDemotionResult(dec.reason)
    return None


__all__ = [
    "ALERT_CHANNEL",
    "DEMOTED_CHANNEL",
    "AlertDemotionResult",
    "maybe_demote_alert",
]
