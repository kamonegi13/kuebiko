# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""候補の 2 段の cos の窓 (2026-11-28、docs/replay_prereg/eventnews_candidate_reach.md §9)。

本文の埋込 (単位ベクトル) の cos で、(cos ≥ 0.60 ∧ 時刻差 ≤ 72h) ∨ (cos ≥ 0.70 ∧ 時刻差 ≤ 14 日) の組。
今の候補 (名前の共有の 3 経路) と和を取り、判定 (``identity_decide``) に回す。両側に埋込のある正解の same の 97.6%・
1,507 組/日 (事前登録の再現)。片側が直近の記事の組だけを作る (毎時の判定済みの組の使い回しを前提)。純粋ロジック。
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime, timedelta

import numpy as np

#: (cos の下限, 時刻差の上限) の段
COS_WINDOW_STAGES: tuple[tuple[float, timedelta], ...] = (
    (0.60, timedelta(hours=72)),
    (0.70, timedelta(days=14)),
)


def cos_window_pairs(
    ids: Sequence[str],
    vectors: Mapping[str, np.ndarray],
    anchor_ts: Mapping[str, datetime],
    recent: Collection[str],
    *,
    stages: Sequence[tuple[float, timedelta]] = COS_WINDOW_STAGES,
) -> set[tuple[str, str]]:
    """直近の記事を一端に持つ、いずれかの段を満たす組 ((小, 大) の順)。同じ事象かどうかは見ない。"""
    usable = [a for a in ids if a in vectors and a in anchor_ts]
    if not usable or not recent:
        return set()
    mat = np.stack([vectors[a] for a in usable]).astype(np.float32)
    ts = np.array([anchor_ts[a].timestamp() for a in usable])
    out: set[tuple[str, str]] = set()
    for i, a in enumerate(usable):
        if a not in recent:
            continue
        sims = mat @ mat[i]
        gap = np.abs(ts - ts[i])
        hit = np.zeros(len(usable), dtype=bool)
        for floor, window in stages:
            hit |= (sims >= floor) & (gap <= window.total_seconds())
        for j in np.nonzero(hit)[0]:
            if j != i:
                b = usable[j]
                out.add((a, b) if a < b else (b, a))
    return out
