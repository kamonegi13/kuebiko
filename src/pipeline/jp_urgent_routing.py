"""配信の経路に日本の緊急の alert (``ALERT_JP_URGENT``) を入れる部品。

``briefing`` の routing の入口から呼ぶ。

判定そのものは ``src/cti/jp_urgent_alert.py`` (純粋関数)。ここは signals への注入 (旗 1) と
影の記録 (旗 shadow) だけ。どちらも例外を握り、配信を止めない。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

from src.cti import jp_urgent_alert as ju
from src.logging_config import get_logger

if TYPE_CHECKING:
    from src.cti.routing_decision import RoutingDecision
    from src.cti.routing_signals import RoutingSignals
    from src.tools.discord_publisher import BriefingMessage

_log = get_logger(__name__)


def _basis_for(
    signals: RoutingSignals,
    severity_axes: Mapping[str, str] | None,
    msg: BriefingMessage,
    body_text: str,
) -> str:
    return ju.jp_urgent_basis(
        jp=signals.jp,
        axes=severity_axes,
        article_type=str(signals.article_type),
        title=msg.title or "",
        summary=msg.summary or "",
        body_text=body_text or "",
    )


def with_jp_urgent(
    signals: RoutingSignals,
    *,
    severity_axes: Mapping[str, str] | None,
    msg: BriefingMessage,
    body_text: str,
) -> RoutingSignals:
    """``ALERT_JP_URGENT=1`` のときだけ ``jp_urgent_basis`` を入れる (0 / shadow は不変)。"""
    if ju.mode() != "1":
        return signals
    basis = _basis_for(signals, severity_axes, msg, body_text)
    return replace(signals, jp_urgent_basis=basis) if basis else signals


def log_jp_urgent_shadow(
    signals: RoutingSignals,
    decision: RoutingDecision,
    *,
    severity_axes: Mapping[str, str] | None,
    article_id: str,
    msg: BriefingMessage,
    body_text: str,
) -> None:
    """``ALERT_JP_URGENT=shadow``: 規則 V2.alert_jp_urgent が入った場合の channel をログに出す。

    配信は変えない。
    """
    if ju.mode() != "shadow":
        return
    try:
        basis = _basis_for(signals, severity_axes, msg, body_text)
        if not basis:
            return
        from src.cti.router import get_source_quality
        from src.cti.routing_rules import evaluate_routing_rules
        from src.cti.routing_v2 import M3B_RULES

        would = evaluate_routing_rules(
            replace(signals, jp_urgent_basis=basis), get_source_quality(), {}, rules=M3B_RULES
        )
        would_channel = would.channel if would is not None else ""
        _log.info(
            ju.SHADOW_EVENT,
            article_id=article_id,
            basis=basis,
            channel=decision.channel,
            would_channel=would_channel,
            changed=would_channel != decision.channel,
        )
    except Exception as e:  # noqa: BLE001 — 影の記録で配信を止めない
        _log.warning("jp_urgent_alert_shadow_failed", error_type=type(e).__name__)


__all__ = ["log_jp_urgent_shadow", "with_jp_urgent"]
