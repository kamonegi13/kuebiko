"""alert channel の降格判定 (R1b、2026-10-11)。

利用者決定 (10-11): 当局 (警察・検察等) による摘発・無力化・起訴・押収・逮捕・制裁指定の発表は
alert にしない (``src.cti.law_enforcement_gate``)。

``orchestrator.py`` の投稿ループから 1 回の非同期呼出で済ませるための薄い層。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.cti.law_enforcement_gate import (
    has_law_enforcement_keyword,
    is_law_enforcement_gate_enabled,
)

if TYPE_CHECKING:
    from datetime import datetime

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
    if is_law_enforcement_gate_enabled() and has_law_enforcement_keyword(
        msg.title or "", msg.summary or ""
    ):
        return AlertDemotionResult("law_enforcement_announcement")
    return None


__all__ = [
    "ALERT_CHANNEL",
    "DEMOTED_CHANNEL",
    "AlertDemotionResult",
    "maybe_demote_alert",
]
