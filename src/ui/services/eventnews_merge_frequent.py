"""頻出の名前の共有で統合の候補にする組の採点 (``eventnews_merge_job`` から切り出し、2026-12-12)。

振る舞いは切り出し前と同じ。``approve_pairs`` は ``eventnews_merge_job`` 側にあり、循環を避けて
関数の中で読む (テストが ``eventnews_merge_job`` の属性を差し替えても効く)。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

import numpy as np

from src.eventnews.merge import frequent_entity_pairs
from src.eventnews.pair_model import PairModel
from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository
from src.ui.services.eventnews_hourly_job import _join_entities_for
from src.ui.services.eventnews_merge_flags import (
    FREQUENT_ENTITY_MIN_COS,
    frequent_merge_enabled,
    frequent_recent_gap,
    frequent_recent_min_proba,
    frequent_recent_mode,
)

if TYPE_CHECKING:
    from src.ui.services.eventnews_merge_job import MergeInputs

_log = get_logger(__name__)


def frequent_entity_edges(
    repo: RunHistoryRepository,
    inputs: MergeInputs,
    model: PairModel,
    *,
    on_pair: Callable[[tuple[str, str]], None] | None = None,
    real_kind: bool | None = None,
    probas_out: dict[tuple[str, str], float] | None = None,
) -> list[tuple[str, str]]:
    """頻出ガードで外した名前を共有する別事象の組を、ML で採点して承認分を返す (2026-10-02)。

    大きく報じられた出来事ほど、当局や大手取引所の名前が窓内で頻出して結合信号から外れ、
    事象が割れていた。本文が十分近い組だけを候補にし、判定は通常の組と同じ ML に委ねる。
    """
    if not frequent_merge_enabled():
        return []
    from src.ui.services import eventnews_merge_job as job  # 循環を避ける (テストの差し替えも通す)

    recent_mode = frequent_recent_mode()
    uncapped = _join_entities_for(repo, list(inputs.members), {})
    gate_titles: dict[str, str] | None = None
    digests: set[str] | None = None
    if recent_mode != "0":
        from src.ui.services.eventnews_hourly_job import _original_titles

        originals = _original_titles(repo, list(inputs.members))
        gate_titles = {
            aid: f"{m.title}\n{originals.get(aid, '')}" for aid, m in inputs.members.items()
        }
        digests = digest_articles(inputs, originals)
    pairs = frequent_entity_pairs(
        uncapped=uncapped,
        capped=inputs.entities,
        item_of=inputs.item_of,
        vectors=inputs.vectors,
        roundups={aid for aid, m in inputs.members.items() if m.is_roundup},
        threshold=FREQUENT_ENTITY_MIN_COS,
        article_ts={aid: m.anchor_ts for aid, m in inputs.members.items()},
        recent_gap=None if recent_mode == "0" else frequent_recent_gap(),
        titles=gate_titles,
        digests=digests,
    )
    probas = probas_out if probas_out is not None else {}
    approved = job.approve_pairs(
        inputs,
        model,
        on_pair=on_pair,
        pairs=sorted(pairs),
        real_kind=real_kind,
        probas_out=probas,
    )
    approved = apply_recent_floor(inputs, approved, probas, recent_mode)
    if pairs:
        _log.info("eventnews_merge_frequent", candidates=len(pairs), approved=len(approved))
    return approved


def digest_articles(inputs: MergeInputs, originals: Mapping[str, str]) -> set[str]:
    """日報・アラートの形の記事 (近さの候補から外す)。"""
    from src.eventnews.digest_form import is_digest_article

    return {
        aid
        for aid, m in inputs.members.items()
        if is_digest_article(m.title, originals.get(aid, ""), m.url, m.body)
    }


def apply_recent_floor(
    inputs: MergeInputs,
    approved: list[tuple[str, str]],
    probas: Mapping[tuple[str, str], float],
    mode: str,
) -> list[tuple[str, str]]:
    """時刻の近さで候補にした組 (cos < 0.80) に確率の下限を掛ける。shadow は記録だけで外す。"""
    if mode == "0":
        return approved
    floor = frequent_recent_min_proba()
    kept: list[tuple[str, str]] = []
    recent: list[tuple[str, str, float]] = []
    for a, b in approved:
        if float(np.dot(inputs.vectors[a], inputs.vectors[b])) >= FREQUENT_ENTITY_MIN_COS:
            kept.append((a, b))
            continue
        p = probas.get((a, b) if a <= b else (b, a), 0.0)
        if p < floor:
            continue
        recent.append((inputs.item_of[a], inputs.item_of[b], round(p, 3)))
        if mode == "1":
            kept.append((a, b))
    if recent:
        _log.info(
            "eventnews_merge_frequent_recent",
            mode=mode,
            edges=len(recent),
            item_pairs=len({tuple(sorted(r[:2])) for r in recent}),
            sample=recent[:20],
        )
    return kept
