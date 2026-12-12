"""人が戻した統合を自動の統合が結び直さない (cannot-link、2026-12-12)。

``event_merge_decisions`` の ``undone_at`` が入った (統合先, 吸収側) の組を「結べない組」として
読み、群を作る union-find (``merge.groups_from_links``) に渡す。旗は無い (戻した判断を守るのは
常に正しい)。戻しが 0 件なら何も変わらない。止めたリンクは ``event_merge_vetoes`` に action
``cannot_link_undone`` で残し、ログ ``eventnews_merge_cannot_link`` に件数を出す。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from src.eventnews.merge import MergeLink, VetoedLink
from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository
from src.ui.services.eventnews_merge_flags import closure_recheck_mode, hub_rescue_block_mode

if TYPE_CHECKING:
    from src.ui.services.eventnews_merge_job import MergePlan

_log = get_logger(__name__)


def load_cannot_link(repo: RunHistoryRepository) -> frozenset[tuple[str, str]]:
    """戻し済みの組。読めないとき (古いスキーマ・DB の不調) は空 (従来どおり) にして警告する。"""
    try:
        return frozenset(repo.list_undone_merge_pairs())
    except Exception as e:  # noqa: BLE001 — 補助の制約。読めなくても統合の段は止めない
        _log.warning("eventnews_merge_cannot_link_load_failed", error_type=type(e).__name__)
        return frozenset()


def proba_priority(probas: Mapping[tuple[str, str], float]) -> Callable[[MergeLink], float]:
    """リンクの優先度 = 根拠の記事対の確率の最大 (確率の高い方を残す)。"""

    def priority(link: MergeLink) -> float:
        return max(
            (probas.get((a, b) if a <= b else (b, a), 0.0) for a, b in link.edges), default=0.0
        )

    return priority


def record_cannot_link_blocks(repo: RunHistoryRepository, plan: MergePlan, now: datetime) -> int:
    """止めたリンクを残す。記録の失敗は大きく残すが統合は止めない。"""
    if not plan.cannot_link_blocked:
        return 0
    try:
        return repo.record_merge_vetoes(plan.cannot_link_blocked, seen_at=now, mode="undone")
    except Exception as e:  # noqa: BLE001 — 補助の記録。統合の成否を巻き込まない
        _log.error(
            "eventnews_merge_cannot_link_record_failed",
            rows=len(plan.cannot_link_blocked),
            error=str(e)[:200],
        )
        return 0


def log_cannot_link(blocked: list[VetoedLink], total: int) -> None:
    if blocked:
        _log.info(
            "eventnews_merge_cannot_link",
            blocked=len(blocked),
            cannot_link_pairs=total,
            pairs=[f"{v.item_a}<>{v.item_b}" for v in blocked[:20]],
        )


def log_closure_gates(
    rescue_blocked: list[tuple[str, str]], closure_vetoes: list[VetoedLink]
) -> None:
    """I-5・I-6 の関門が止めた組のログ (``eventnews_merge_job`` から移した)。"""
    if rescue_blocked:
        _log.info(
            "eventnews_merge_hub_rescue_block",
            mode=hub_rescue_block_mode(),
            pairs=[f"{a}->{b}" for a, b in rescue_blocked[:20]],
            count=len(rescue_blocked),
        )
    if closure_vetoes:
        _log.info(
            "eventnews_merge_closure_recheck",
            mode=closure_recheck_mode(),
            pairs=[f"{v.item_a}<>{v.item_b}" for v in closure_vetoes[:20]],
            count=len(closure_vetoes),
        )
