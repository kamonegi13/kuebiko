# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の 1 経路の判定の影の記録 (``EVENTNEWS_ONE_PATH=shadow``、2026-11-28)。

docs/eventnews_grouping_redesign.md §3・§4 の段 4。毎時の統合の段の後に、
候補 (今の候補 = v2 の影の記録と同じ 4 経路 ∪ 2 段の cos の窓) について、
**毎時の参加** (直近の記事 → 候補の相手の事象) と**統合** (候補で繋がる事象の組・この回に本番が統合した組) を
同じ関数 ``identity_decide.decide`` (承認を要する形・範囲の除外、問い v3 + RF) で判定し、
本番の状態 (記事がその事象にいるか・本番が統合したか) と並べて構造化ログ ``eventnews_one_path_decision``
(``shadow_events`` に残る) に出す。**群化・統合の出力は変えない** (DB へ書くのは問いの確率の使い回しの表だけ)。

記録するのは本番と新しい判定のどちらかが「結ぶ」とした判定だけ (両方「結ばない」は件数だけ要約に出す)。
問いは 1 回 ``PROBE_PAIRS_PER_RUN`` 組・``PROBE_BUDGET_SECONDS`` 秒まで、同じ新しい記事の組を続けて問う。
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from src.eventnews import judge_v3
from src.eventnews.article_scope import (
    ArticleScope,
    ChainedScopeProvider,
    SemanticGateScopeProvider,
    roundup_only_provider,
)
from src.eventnews.cos_window import cos_window_pairs
from src.eventnews.identity_decide import Decision, decide, select_pairs
from src.eventnews.judge_v2 import ArticleSide
from src.eventnews.judge_v3 import ProbeV3
from src.eventnews.pair_probe_v3 import (
    QUESTION_VERSION_V3,
    ArticleText,
    probe_current_g4,
    probe_pair_v3,
)
from src.logging_config import get_logger
from src.storage.repo_pair_judge_v2 import PairProbeRow, pair_key
from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

MODE_ENV = "EVENTNEWS_ONE_PATH"
RECENT_HOURS = 24
PROBE_PAIRS_PER_RUN = 120
PROBE_BUDGET_SECONDS = 90.0
#: 1 回に判定する事象の組 (統合の経路) の上限
MERGE_EVENT_PAIRS_MAX = 300
PATH_HOURLY = "hourly"
PATH_MERGE = "merge"

Pair = tuple[str, str]


def mode() -> str:
    """``0`` (既定) / ``shadow``。読めない値は 0。"""
    raw = os.environ.get(MODE_ENV, "0").strip().lower()
    return "shadow" if raw == "shadow" else "0"


def _ordered(p: Pair) -> Pair:
    return (p[0], p[1]) if p[0] < p[1] else (p[1], p[0])


def _new_first(sides: Mapping[str, ArticleSide], a: str, b: str) -> Pair:
    """問いの記事A (新しい記事) を先に。同時刻は記事 id の大きい側 (学習の取り直しと同じ規則)。"""
    ka, kb = (sides[a].member.anchor_ts, a), (sides[b].member.anchor_ts, b)
    return (a, b) if ka >= kb else (b, a)


def _members_by_item(
    sides: Mapping[str, ArticleSide], item_of: Mapping[str, str]
) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for a in sorted(sides):
        if a in item_of:
            out.setdefault(item_of[a], []).append(a)
    return out


def _production_merges(groups: Iterable[Any]) -> set[Pair]:
    out: set[Pair] = set()
    for g in groups:
        items = [g.target, *g.absorbed]
        out |= {_ordered((x, y)) for i, x in enumerate(items) for y in items[i + 1 :]}
    return out


def plan_decisions(
    *,
    recent: set[str],
    candidates: Iterable[Pair],
    item_of: Mapping[str, str],
    members: Mapping[str, Sequence[str]],
    production_merges: set[Pair],
) -> tuple[list[tuple[str, str, str]], list[Pair]]:
    """判定する (経路, 左, 右) の一覧。毎時 = (記事, 事象)、統合 = (事象, 事象)。純粋。"""
    hourly: set[tuple[str, str]] = set()
    events: set[Pair] = set(production_merges)
    for a, b in candidates:
        ia, ib = item_of.get(a), item_of.get(b)
        if ia is None or ib is None:
            continue
        for c, other in ((a, ib), (b, ia)):
            if c in recent:
                hourly.add((c, other))
                hourly.add((c, item_of[c]))
        if ia != ib:
            events.add(_ordered((ia, ib)))
    merge_pairs = sorted(events, key=lambda e: (e not in production_merges, e))[
        :MERGE_EVENT_PAIRS_MAX
    ]
    rows = [(PATH_HOURLY, c, e) for c, e in sorted(hourly) if e in members]
    rows += [(PATH_MERGE, x, y) for x, y in merge_pairs if x in members and y in members]
    return rows, merge_pairs


def _sides_for(
    left: str, right: str, path: str, members: Mapping[str, Sequence[str]]
) -> tuple[list[str], list[str]]:
    if path == PATH_HOURLY:
        return [left], [m for m in members[right] if m != left]
    return list(members[left]), list(members[right])


async def _probe(
    repo: RunHistoryRepository,
    sides: Mapping[str, ArticleSide],
    needed: Sequence[Pair],
    *,
    model: str,
    config: Any,
    started: float,
) -> dict[Pair, ProbeV3]:
    keys = [pair_key(*_ordered(p)) for p in needed]
    cached = repo.get_pair_probes(keys, question_version=QUESTION_VERSION_V3, model=model)
    out: dict[Pair, ProbeV3] = {}
    new_rows: list[PairProbeRow] = []
    for p in needed:
        o = _ordered(p)
        k = pair_key(*o)
        if k in cached:
            out[o] = ProbeV3(cached[k].p_def, cached[k].p_cur)
            continue
        if (
            len(new_rows) >= PROBE_PAIRS_PER_RUN
            or time.monotonic() - started > PROBE_BUDGET_SECONDS
        ):
            continue
        n, other = _new_first(sides, *o)
        mn, mo = sides[n].member, sides[other].member
        p_def = await probe_pair_v3(
            ArticleText(mn.title, mn.summary),
            ArticleText(mo.title, mo.summary),
            config=config,
            model=model,
        )
        ma, mb = sides[o[0]].member, sides[o[1]].member
        p_cur = await probe_current_g4(
            (ma.title, ma.summary, ma.feed_title),
            (mb.title, mb.summary, mb.feed_title),
            config=config,
            model=model,
        )
        out[o] = ProbeV3(p_def, p_cur)
        new_rows.append(
            PairProbeRow(k, QUESTION_VERSION_V3, model, dict(p_def) if p_def else None, p_cur)
        )
    repo.put_pair_probes(new_rows)
    return out


def _log_decision(path: str, left: str, right: str, prod: bool, d: Decision) -> None:
    _log.info(
        "eventnews_one_path_decision",
        path=path,
        left=left,
        right=right,
        production=prod,
        one_path=d.join,
        reason=d.reason,
        p_max=None if d.p_max is None else round(d.p_max, 4),
        n_scored=d.n_scored,
        n_selected=d.n_selected,
    )


async def run_one_path_shadow(
    repo: RunHistoryRepository, inputs: Any, *, production_groups: Sequence[Any] = ()
) -> dict[str, object]:
    """影の記録の本体。旗 0 は何もしない。失敗は呼び手が握る (統合の段を止めない)。"""
    if mode() != "shadow":
        return {"skipped": "flag_off"}
    model_v3 = judge_v3.load_model()
    if model_v3 is None or inputs is None:
        _log.warning("eventnews_one_path_shadow_unavailable", model=model_v3 is not None)
        return {"skipped": "model_missing"}
    from src.config_loader import load_app_config
    from src.tools.model_tiers import Step, resolve_step_model
    from src.ui.services.pair_judge_v2_shadow import _candidates, _sides

    started = time.monotonic()
    probe_model = resolve_step_model(Step.PAIR_JUDGE)
    sides = _sides(repo, inputs)
    # 範囲 = 意味の関門の記録 (無い記事は unknown) → 記録の無い記事だけ今の本番の規則 (まとめ記事は参加しない)
    scopes: Mapping[str, ArticleScope] = ChainedScopeProvider(
        SemanticGateScopeProvider(repo),
        roundup_only_provider({a: s.kind for a, s in sides.items()}),
    ).scopes(sorted(sides))
    now = datetime.now(UTC)
    recent = {
        a for a, s in sides.items() if s.member.anchor_ts >= now - timedelta(hours=RECENT_HOURS)
    }
    cands = set(_candidates(repo, inputs, sides)) | cos_window_pairs(
        sorted(sides),
        {a: s.vector for a, s in sides.items()},
        {a: s.member.anchor_ts for a, s in sides.items()},
        recent,
    )
    members = _members_by_item(sides, inputs.item_of)
    prod_merges = _production_merges(production_groups)
    rows, _ = plan_decisions(
        recent=recent,
        candidates=cands,
        item_of=inputs.item_of,
        members=members,
        production_merges=prod_merges,
    )

    def cos_of(a: str, b: str) -> float:
        return float(np.dot(sides[a].vector, sides[b].vector))

    selected = {
        (path, left, right): select_pairs(
            *_sides_for(left, right, path, members), cos_of=cos_of, scopes=scopes
        )
        for path, left, right in rows
    }
    needed = sorted({_ordered(p) for pairs in selected.values() for p in pairs})
    needed.sort(key=lambda p: (_new_first(sides, *p)[0], -cos_of(*p)))  # 同じ新しい記事を続けて問う
    probes = await _probe(
        repo, sides, needed, model=probe_model, config=load_app_config(), started=started
    )
    scores: dict[Pair, float] = {
        o: model_v3.probability(judge_v3.feature_vector_v3(sides[o[0]], sides[o[1]], pr))
        for o, pr in probes.items()
    }

    def p_same_of(a: str, b: str) -> float | None:
        return scores.get(_ordered((a, b)))

    counts = {
        "decisions": 0,
        "both_join": 0,
        "only_production": 0,
        "only_one_path": 0,
        "neither": 0,
        "incomplete": 0,
    }
    for path, left, right in rows:
        lsides, rsides = _sides_for(left, right, path, members)
        if not rsides:
            continue  # 記事 1 件の自分の事象 (比べる相手がいない)
        d = decide(
            lsides, rsides, cos_of=cos_of, p_same_of=p_same_of, scopes=scopes, tau=model_v3.tau
        )
        prod = (
            inputs.item_of.get(left) == right
            if path == PATH_HOURLY
            else _ordered((left, right)) in prod_merges
        )
        counts["decisions"] += 1
        counts["incomplete"] += int(d.n_selected > 0 and not d.complete)
        key = (
            "both_join"
            if prod and d.join
            else "only_production"
            if prod
            else "only_one_path"
            if d.join
            else "neither"
        )
        counts[key] += 1
        if prod or d.join:
            _log_decision(path, left, right, prod, d)
    summary: dict[str, object] = {
        **counts,
        "candidates": len(cands),
        "pairs_needed": len(needed),
        "pairs_scored": len(scores),
        "elapsed_s": round(time.monotonic() - started, 1),
        "model_match": probe_model == model_v3.probe_model,
    }
    _log.info("eventnews_one_path_shadow", **summary)
    return summary
