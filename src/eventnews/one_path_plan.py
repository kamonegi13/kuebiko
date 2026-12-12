# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の 1 経路の判定を統合の計画にする純粋ロジック (2026-12-12、``EVENTNEWS_ONE_PATH=1``)。

``identity_decide.decide`` が承認した事象の組を ``MergeLink`` にし、統合の関門
(勧告のハブ・焦点の照合・時間差・月次レポートの期間) を今の設定のまま当て、
``merge.groups_from_links`` で群にする。DB・LLM には触れない。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta

import numpy as np

from src.eventnews.hub_split import HubSplitCheck
from src.eventnews.identity_decide import Decision
from src.eventnews.merge import (
    LinkVeto,
    MergeGroup,
    MergeLink,
    VetoedLink,
    _hub_split,
    _vetoed,
    cve_sets_disjoint,
    exceeds_time_gap,
    focal_cves_by_item,
    hub_core_cves,
    is_bulletin_cve_bridge,
    is_hub_minor_cve_edge,
    reports_of_different_periods,
)

Pair = tuple[str, str]
EventDecision = tuple[str, str, Decision]

#: 1 回に判定する事象の組の上限 (影の記録の ``MERGE_EVENT_PAIRS_MAX`` と同じ)
EVENT_PAIRS_MAX = 300


def _ordered(p: Pair) -> Pair:
    return (p[0], p[1]) if p[0] < p[1] else (p[1], p[0])


def rank_event_pairs(
    candidates: Iterable[Pair],
    item_of: Mapping[str, str],
    cos_of: Callable[[str, str], float],
    *,
    limit: int = EVENT_PAIRS_MAX,
) -> list[Pair]:
    """候補の記事対から別事象の組を作り、記事対の cos の最大が高い順に ``limit`` 組まで返す。"""
    best: dict[Pair, float] = {}
    for a, b in candidates:
        ia, ib = item_of.get(a), item_of.get(b)
        if ia is None or ib is None or ia == ib:
            continue
        key = _ordered((ia, ib))
        best[key] = max(best.get(key, -1.0), cos_of(a, b))
    return sorted(best, key=lambda k: (-best[k], k))[: max(0, limit)]


def merge_links(
    decisions: Sequence[EventDecision],
    *,
    edge_ok: Callable[[str, str], bool] | None = None,
) -> list[MergeLink]:
    """承認した判定 (join) だけを ``MergeLink`` にする。根拠の記事対は確率が最大だった 1 組。

    ``edge_ok`` が偽を返す記事対 (時間差・期間の関門) の組は結ばない。救済 (``rescued``) は無い。
    """
    links: list[MergeLink] = []
    for x, y, d in decisions:
        if not d.join or d.best_pair is None:
            continue
        a, b = _ordered(d.best_pair)
        if edge_ok is not None and not edge_ok(a, b):
            continue
        ia, ib = _ordered((x, y))
        links.append(MergeLink(ia, ib, ((a, b),), rescued=False))
    return sorted(links, key=lambda lk: (lk.item_a, lk.item_b))


def edge_gate(
    article_ts: Mapping[str, datetime] | None,
    max_gap: timedelta | None,
    report_periods: Mapping[str, str] | None,
    *,
    item_of: Mapping[str, str] | None = None,
    entities: Mapping[str, frozenset[tuple[str, str]]] | None = None,
    cve_disjoint: bool = False,
    bulletin_bridge: bool = False,
    hub_gate: bool = False,
) -> Callable[[str, str], bool]:
    """根拠の記事対に掛ける関門 (``plan_merges`` と同じ関数・同じ旗の意味、結ぶ組を減らす向きだけ)。

    時間差の上限・月次レポートの期間・主題の CVE の食い違い・一括の勧告の橋・ハブの主題でない CVE。
    CVE 系の 3 つは ``item_of`` と ``entities`` が要る (無ければ掛けない)。
    """
    ents = entities or {}
    items = item_of or {}
    focal = focal_cves_by_item(items, ents) if cve_disjoint and items else {}
    cores = hub_core_cves(items, ents) if hub_gate and items else {}
    empty: frozenset[tuple[str, str]] = frozenset()

    def ok(a: str, b: str) -> bool:
        ia, ib = items.get(a), items.get(b)
        if focal and ia and ib and cve_sets_disjoint(focal, ia, ib):
            return False
        ea, eb = ents.get(a, empty), ents.get(b, empty)
        shared = tuple(sorted(ea & eb))
        if bulletin_bridge and is_bulletin_cve_bridge(ea, eb, shared):
            return False
        if cores and is_hub_minor_cve_edge(shared, (cores.get(ia or ""), cores.get(ib or ""))):
            return False
        if report_periods and reports_of_different_periods(report_periods, a, b):
            return False
        return not (article_ts and exceeds_time_gap(article_ts, a, b, max_gap))

    return ok


def gate_links(
    links: Sequence[MergeLink],
    *,
    hub_split: HubSplitCheck | None,
    hub_split_enforce: bool,
    hub_split_out: list[VetoedLink] | None,
    link_veto: LinkVeto | None,
    veto_enforce: bool,
    vetoed_out: list[VetoedLink] | None,
) -> list[MergeLink]:
    """勧告のハブの関門 → 焦点の照合の順に当てる (``plan_merges`` と同じ関数・同じ順)。"""
    kept: list[MergeLink] = []
    for lk in links:
        n = len(lk.edges)
        if hub_split is not None and _hub_split(
            hub_split, lk.item_a, lk.item_b, n, False, enforce=hub_split_enforce, out=hub_split_out
        ):
            continue
        if link_veto is not None and _vetoed(
            link_veto, lk.item_a, lk.item_b, n, veto_enforce=veto_enforce, out=vetoed_out
        ):
            continue
        kept.append(lk)
    return kept


def closure_gaps(groups: Sequence[MergeGroup]) -> int:
    """3 事象以上の群で、統合先と吸収側の直接の承認が無い組の数 (推移で結んだ組。記録用)。"""
    gaps = 0
    for g in groups:
        if len(g.absorbed) < 2:
            continue
        direct = {_ordered((lk.item_a, lk.item_b)) for lk in g.links}
        gaps += sum(1 for a in g.absorbed if _ordered((g.target, a)) not in direct)
    return gaps


def cos_matrix_free(vectors: Mapping[str, np.ndarray]) -> Callable[[str, str], float]:
    """正規化済みの埋込から cos を引く関数 (欠けは 0.0)。"""

    def cos_of(a: str, b: str) -> float:
        va, vb = vectors.get(a), vectors.get(b)
        return float(np.dot(va, vb)) if va is not None and vb is not None else 0.0

    return cos_of
