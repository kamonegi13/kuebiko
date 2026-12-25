"""配信の経路に日本の緊急の alert を入れる部品 (2026-12-11 確定)。

``briefing`` の routing の入口から呼ぶ。
判定そのものは ``src/cti/jp_urgent_alert.py`` (純粋関数)。ここは signals への注入だけ。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

from src.cti import jp_urgent_alert as ju

if TYPE_CHECKING:
    from src.cti.routing_signals import RoutingSignals
    from src.tools.discord_publisher import BriefingMessage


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
    """``jp_urgent_basis`` が当たれば signals に入れる。"""
    basis = _basis_for(signals, severity_axes, msg, body_text)
    return replace(signals, jp_urgent_basis=basis) if basis else signals


__all__ = ["with_jp_urgent"]
