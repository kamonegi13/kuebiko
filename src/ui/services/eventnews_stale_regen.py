"""古くなった版の作り直しの段 (``EVENTNEWS_STALE_REGEN``、規則は ``src.eventnews.stale_regen``)。

統合の段 (``eventnews_merge_job.merge_and_regenerate``) の再生成の後に、同じ時間予算の残りで
走る。``shadow`` は候補をログに出すだけで LLM を呼ばない。``1`` は ``runner.generate_pending``
(遡及生成と同じ口) で版を 1 つ足す — 現在の版は残り、current_version が進む。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from src.config_loader import load_app_config
from src.eventnews import stale_regen
from src.eventnews.models import ENTITY_FREQ_WINDOW_HOURS, ItemState, MemberArticle
from src.eventnews.stale_regen import StaleRow
from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository
from src.tools.model_tiers import Step, build_llm_for
from src.ui.services.eventnews_hourly_job import _entity_counts, _load_members

_log = get_logger(__name__)

#: shadow のログに載せる事象 id の上限 (行を長くしない)
_LOG_IDS_MAX = 20


def stale_targets(
    repo: RunHistoryRepository, now: datetime
) -> list[tuple[StaleRow, tuple[str, ...]]]:
    """作り直す候補 (優先順)。"""
    rows = repo.stale_event_rows(active_since=now - timedelta(days=stale_regen.STALE_ACTIVE_DAYS))
    return stale_regen.rank_stale(rows, min_new=stale_regen.min_new_members())


def _hydrate(
    repo: RunHistoryRepository, item_ids: list[str]
) -> list[tuple[ItemState, list[MemberArticle]]]:
    counts = _entity_counts(repo, datetime.now(UTC) - timedelta(hours=ENTITY_FREQ_WINDOW_HOURS))
    records = [r for r in (repo.get_event_item(i) for i in item_ids) if r is not None]
    members_by_id = _load_members(repo, [a for r in records for a in r.state.member_ids], counts)
    return [
        (r.state, [members_by_id[a] for a in r.state.member_ids if a in members_by_id])
        for r in records
    ]


async def run_stale_regen(
    repo: RunHistoryRepository,
    *,
    stop_when: Callable[[], bool] | None = None,
) -> dict[str, object]:
    """旗に従って古い版を作り直す。戻り値は件数の要約 (ログ・段の結果用)。"""
    m = stale_regen.mode()
    if m == "0":
        return {"mode": m}
    targets = stale_targets(repo, datetime.now(UTC))
    if not targets:
        return {"mode": m, "candidates": 0}
    reasons: dict[str, int] = {}
    for _, why in targets:
        for r in why:
            reasons[r] = reasons.get(r, 0) + 1
    if m == "shadow":
        _log.info(
            "eventnews_stale_regen_shadow",
            candidates=len(targets),
            reasons=reasons,
            item_ids=[t.item_id for t, _ in targets[:_LOG_IDS_MAX]],
        )
        return {"mode": m, "candidates": len(targets), "reasons": reasons}
    from src.eventnews.runner import generate_pending

    picked = [t.item_id for t, _ in targets[: stale_regen.per_run()]]
    config = load_app_config()
    stats = await generate_pending(
        repo,
        _hydrate(repo, picked),
        lambda: build_llm_for(Step.EVENT_NEWS, config),
        stop_when=stop_when,
    )
    _log.info(
        "eventnews_stale_regen",
        candidates=len(targets),
        reasons=reasons,
        item_ids=picked,
        generated=stats.generated,
        failed=stats.failed,
        skipped=stats.skipped,
    )
    return {
        "mode": m,
        "candidates": len(targets),
        "regenerated": stats.generated,
        "failed": stats.failed,
    }


__all__ = ["run_stale_regen", "stale_targets"]
