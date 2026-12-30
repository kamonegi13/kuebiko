"""クラスタ別 active_titles 絞り込み (WF-2-02a、旗 ``DETECT_CLUSTER_ACTIVE_TITLES``)。

``score_merge_pairs()`` の 2-tuple 戻り値契約を壊さず、別ヘルパ
``load_cluster_situation_vectors()`` で情勢題名・記事要約の単位ベクトルを読み込む
(``merge_enabled=False`` 時も動作)。直近更新上位 5 件の安全枠は
``detect_active_titles`` 絞り込み前の ``situation_keys`` から取得する。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from src.logging_config import get_logger
from src.tools import env

if TYPE_CHECKING:
    from src.assessment.assignment import ArticleKeys, SituationKeys
    from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

DETECT_CLUSTER_ACTIVE_TITLES_ENV = "DETECT_CLUSTER_ACTIVE_TITLES"
_ON_VALUES = frozenset({"1", "true", "yes", "on"})

#: 10-01〜10-29 較正窓 (118 統合バンドル) 実測確定: cos>=0.40・max=25 で再現率 98.31% (-83%)
CLUSTER_TITLE_COS_THRESHOLD = 0.40
#: 類似度枠の上限件数 (安全枠 5 件とは別枠で確実に残す)
CLUSTER_TITLE_MAX = 25
#: ``detect_active_titles`` 絞り込み前の全 ``situation_keys`` から確保する直近更新安全枠
CLUSTER_RECENT_SAFETY_K = 5


def detect_cluster_active_titles_enabled() -> bool:
    """``DETECT_CLUSTER_ACTIVE_TITLES=1`` のときだけクラスタ別絞り込みを有効化 (既定 0)。"""
    return env.flag(DETECT_CLUSTER_ACTIVE_TITLES_ENV, "0").strip().lower() in _ON_VALUES


def _recency_key(sit: SituationKeys) -> str:
    row = sit.row
    return str(getattr(row, "updated_at", "") or row.last_evidence_at or row.opened_at or "")


async def load_cluster_situation_vectors(
    *,
    candidate_ids: Sequence[str],
    active_titles: Sequence[str],
    situation_keys: Sequence[SituationKeys],
    repo: RunHistoryRepository,
    save_fresh: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """クラスタ別絞り込み用に情勢題名・候補記事要約の単位ベクトルを取得する。

    ``score_merge_pairs`` と分離しているため ``merge_enabled=False`` 時も動作し、
    既存の 2-tuple モック契約を壊さない。
    """
    from src.assessment import stateful

    wanted = set(active_titles)
    sits = [k for k in situation_keys if k.row.title in wanted]
    aids = [a for a in candidate_ids if a]
    if not sits or not aids:
        return {}, {}
    kept = {k.row.situation_id: list(aids) for k in sits}
    titles_by_sid = {k.row.situation_id: k.row.title for k in sits}
    return await stateful._gate_vectors(  # noqa: SLF001
        kept, titles_by_sid, repo, save_fresh=save_fresh
    )


def _recent_safety_titles(
    situation_keys: Sequence[SituationKeys],
    *,
    safety_k: int,
) -> list[str]:
    if safety_k <= 0:
        return []
    active = [
        k for k in situation_keys if k.row.status == "active" and str(k.row.title or "").strip()
    ]
    ordered = sorted(active, key=lambda k: (_recency_key(k), k.row.situation_id), reverse=True)
    out: list[str] = []
    seen: set[str] = set()
    for k in ordered:
        title = str(k.row.title).strip()
        if title and title not in seen:
            out.append(title)
            seen.add(title)
            if len(out) >= safety_k:
                break
    return out


def filter_cluster_active_titles(
    *,
    cluster_ids: Sequence[str],
    active_titles: Sequence[str],
    situation_keys: Sequence[SituationKeys],
    sit_vecs: Mapping[str, Any],
    art_vecs: Mapping[str, Any],
    art_keys: Mapping[str, ArticleKeys] | None = None,
    cos_threshold: float = CLUSTER_TITLE_COS_THRESHOLD,
    max_titles: int = CLUSTER_TITLE_MAX,
    recent_safety_k: int = CLUSTER_RECENT_SAFETY_K,
) -> list[str]:
    """クラスタに関連する情勢題名 + 直近更新安全枠 (上位 5 件) を返す (純粋関数)。

    埋込ベクトルが欠落している場合は fail-open で ``active_titles`` 全件を返す。
    """
    if not active_titles:
        return []
    cluster_vecs = [art_vecs[a] for a in cluster_ids if a in art_vecs and art_vecs[a] is not None]
    if not sit_vecs or not cluster_vecs:
        return list(active_titles)

    cluster_strong: set[str] = set()
    if art_keys is not None:
        for aid in cluster_ids:
            ak = art_keys.get(aid)
            if ak is not None:
                cluster_strong.update(ak.strong)

    wanted = set(active_titles)
    scored: list[tuple[int, float, int, str]] = []
    seen_titles: set[str] = set()
    for idx, k in enumerate(situation_keys):
        title = str(k.row.title or "").strip()
        if not title or title not in wanted or title in seen_titles:
            continue
        seen_titles.add(title)
        svec = sit_vecs.get(k.row.situation_id)
        if svec is None:
            continue
        max_cos = max(float(np.dot(svec, avec)) for avec in cluster_vecs)
        has_strong = 1 if (cluster_strong and bool(k.strong & cluster_strong)) else 0
        if has_strong or max_cos >= cos_threshold:
            scored.append((has_strong, max_cos, -idx, title))

    scored.sort(reverse=True)
    selected = [title for _st, _cos, _neg, title in scored[:max_titles]]
    selected_set = set(selected)
    for title in _recent_safety_titles(situation_keys, safety_k=recent_safety_k):
        if title not in selected_set:
            selected.append(title)
            selected_set.add(title)
    return selected
