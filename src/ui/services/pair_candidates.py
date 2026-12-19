# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の対の候補と記事側の入力を組む共通部品。

``pair_judge_v2_shadow`` (2026-12-19 撤去) から切り出した。1 経路の判定
(``one_path_live``・``one_path_shadow``) と学習スクリプトが共有する。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from src.eventnews.judge_v2 import ArticleSide
from src.eventnews.merge import candidate_pairs_by_entity, frequent_entity_pairs
from src.storage.run_history import RunHistoryRepository

KNN_MIN_COS = 0.60
KNN_GAP_HOURS = 72
RECENT_HOURS = 24
#: 配信直前の重複判定で抑止した組の経路名の接頭辞 (後ろに一致の層の理由)
DEDUP_SOURCE_PREFIX = "dedup:"


def _sides(repo: RunHistoryRepository, inputs: Any) -> dict[str, ArticleSide]:
    from src.ui.services import eventnews_merge_job as merge_job
    from src.ui.services.eventnews_hourly_job import _join_entities_for, _original_titles

    ids = [a for a in inputs.members if a in inputs.vectors]
    unc = _join_entities_for(repo, ids, {})
    originals = _original_titles(repo, ids)
    digests = merge_job._digest_articles(inputs, originals)
    kinds = repo.get_article_kinds(ids)
    return {
        a: ArticleSide(
            member=inputs.members[a],
            vector=inputs.vectors[a],
            summary_vector=inputs.summary_vectors.get(a),
            kind=kinds.get(a, "other") or "other",
            capped=frozenset(inputs.entities.get(a, frozenset())),
            uncapped=frozenset(unc.get(a, ())),
            gate_title=f"{inputs.members[a].title}\n{originals.get(a, '')}",
            is_digest=a in digests,
        )
        for a in ids
    }


def _knn_pairs(inputs: Any, ids: list[str], recent: set[str]) -> set[tuple[str, str]]:
    """直近の記事を一端に持つ、本文の近傍 (cos ≥ 0.60・72h・別事象) の組。"""
    if not recent:
        return set()
    mat = np.stack([inputs.vectors[a] for a in ids]).astype(np.float32)
    ts = np.array([inputs.members[a].anchor_ts.timestamp() for a in ids])
    item = [inputs.item_of[a] for a in ids]
    out: set[tuple[str, str]] = set()
    for i, a in enumerate(ids):
        if a not in recent:
            continue
        sims = mat @ mat[i]
        for j in np.nonzero((sims >= KNN_MIN_COS) & (np.abs(ts - ts[i]) <= KNN_GAP_HOURS * 3600))[
            0
        ]:
            if j != i and item[j] != item[i]:
                out.add((a, ids[j]) if a < ids[j] else (ids[j], a))
    return out


def _candidates(
    repo: RunHistoryRepository, inputs: Any, sides: dict[str, ArticleSide]
) -> dict[tuple[str, str], str]:
    from src.ui.services import eventnews_merge_job as merge_job

    now = datetime.now(UTC)
    recent = {
        a for a, s in sides.items() if s.member.anchor_ts >= now - timedelta(hours=RECENT_HOURS)
    }

    def keep(p: tuple[str, str]) -> bool:
        return (p[0] in recent or p[1] in recent) and inputs.item_of[p[0]] != inputs.item_of[p[1]]

    src: dict[tuple[str, str], str] = {}
    # 配信直前の重複で抑止した組 (今の判定 = 同じ)。同じ事象の中でも記録する (11-27、手順 2)
    for art, root, layer in repo.recent_duplicate_pairs(RECENT_HOURS):
        if art in sides and root in sides:
            src[(art, root) if art < root else (root, art)] = f"{DEDUP_SOURCE_PREFIX}{layer}"
    for p in candidate_pairs_by_entity(inputs.entities, vectors=inputs.vectors):
        if p[0] in sides and p[1] in sides and keep(p):
            src.setdefault(p, "entity")
    freq = frequent_entity_pairs(
        uncapped={a: s.uncapped for a, s in sides.items()},
        capped=inputs.entities,
        item_of=inputs.item_of,
        vectors=inputs.vectors,
        roundups={a for a, s in sides.items() if s.member.is_roundup},
        threshold=merge_job.FREQUENT_ENTITY_MIN_COS,
        article_ts={a: s.member.anchor_ts for a, s in sides.items()},
        recent_gap=timedelta(hours=KNN_GAP_HOURS),
        titles={a: s.gate_title for a, s in sides.items()},
        digests={a for a, s in sides.items() if s.is_digest},
    )
    for p in freq:
        if p[0] in sides and p[1] in sides and keep(p):
            src.setdefault(p, "frequent")
    for p in _knn_pairs(inputs, sorted(sides), recent):
        src.setdefault(p, "knn")
    return src


__all__ = [
    "DEDUP_SOURCE_PREFIX",
    "KNN_GAP_HOURS",
    "KNN_MIN_COS",
    "RECENT_HOURS",
    "_candidates",
    "_sides",
]
