# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の対の判定 v2 の影の記録 (``PAIR_JUDGE_V2=shadow``、2026-11-27)。

毎時の統合の段の後に、S4 の候補 (今の候補 = 固有名の共有 ∪ 頻出名の近さの経路、∪ 本文の近傍 cos ≥ 0.60・72h) のうち、
直近 ``RECENT_HOURS`` に入った記事を含む組と、同じ時間に配信直前の重複判定で抑止した組 (記事, 根) に、今の判定役と v2 の判定を当てて ``pair_judge_v2_shadow`` に並べて残す。
**本番の統合・群化の判断は変えない**。問いの確率は ``event_pair_probe`` に残して使い回す。
docs/eventnews_grouping_plan_v2.md §15。
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from src.config_loader import load_app_config
from src.eventnews import judge_v2, pair_model, pair_shadow
from src.eventnews.judge_v2 import ArticleSide, PairProbe
from src.eventnews.merge import candidate_pairs_by_entity, frequent_entity_pairs
from src.eventnews.pair_features import pair_features
from src.eventnews.pair_probe import QUESTION_VERSION, probe_pair
from src.logging_config import get_logger
from src.storage.repo_pair_judge_v2 import PairJudgeV2ShadowRow, PairProbeRow, pair_key
from src.storage.run_history import RunHistoryRepository
from src.tools.model_tiers import Step, resolve_step_model

_log = get_logger(__name__)

KNN_MIN_COS = 0.60
KNN_GAP_HOURS = 72
RECENT_HOURS = 24
PROBE_PAIRS_PER_RUN = 60
PROBE_BUDGET_SECONDS = 60.0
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


def _old(
    inputs: Any, sides: dict[str, ArticleSide], p: tuple[str, str], source: str, model: Any
) -> tuple[float, bool]:
    from src.ui.services import eventnews_merge_job as merge_job

    a, b = sides[p[0]], sides[p[1]]
    f = pair_features(
        pair_shadow.build_side(a.member, a.vector, a.summary_vector, "other"),
        pair_shadow.build_side(b.member, b.vector, b.summary_vector, "other"),
    ) + [0.0, 0.0]
    prob = float(model.probability(f))
    if source == "entity":
        return prob, bool(model.joins(f, llm_available=False))
    if source == "frequent":
        cos = float(np.dot(a.vector, b.vector))
        ok = (
            cos >= merge_job.FREQUENT_ENTITY_MIN_COS
            or prob >= merge_job.frequent_recent_min_proba()
        )
        return prob, bool(model.joins(f, llm_available=False) and ok)
    if source.startswith(DEDUP_SOURCE_PREFIX):
        return prob, True  # 配信直前の重複判定は同じとして抑止した
    return prob, False  # 近傍だけの組は今は候補でない


_SOURCE_RANK = {"entity": 1, "frequent": 2, "knn": 3}


def _priority(sides: dict[str, ArticleSide], p: tuple[str, str], source: str) -> tuple[int, float]:
    """問う順: 配信直前の重複の組 → 固有名の共有 → 頻出名 → 本文の近傍 (cos の高い順)。"""
    rank = 0 if source.startswith(DEDUP_SOURCE_PREFIX) else _SOURCE_RANK.get(source, 4)
    return rank, -float(np.dot(sides[p[0]].vector, sides[p[1]].vector))


async def run_pair_judge_v2_shadow(repo: RunHistoryRepository, inputs: Any) -> dict[str, object]:
    """影の記録の本体。失敗は呼び手が握る (統合の段を止めない)。"""
    if judge_v2.mode() != "shadow":
        return {"skipped": "flag_off"}
    model_v2 = judge_v2.load_model()
    model_old = pair_model.load_model()
    if model_v2 is None or model_old is None or inputs is None:
        _log.warning(
            "pair_judge_v2_shadow_unavailable", v2=model_v2 is not None, old=model_old is not None
        )
        return {"skipped": "model_missing"}
    started = time.monotonic()
    config = load_app_config()
    probe_model = resolve_step_model(Step.PAIR_JUDGE)
    sides = _sides(repo, inputs)
    cands = _candidates(repo, inputs, sides)
    order = sorted(cands, key=lambda p: _priority(sides, p, cands[p]))
    cached = repo.get_pair_probes(
        [pair_key(*p) for p in order], question_version=QUESTION_VERSION, model=probe_model
    )
    probes: dict[tuple[str, str], PairProbe] = {
        p: PairProbe(cached[pair_key(*p)].p_def, cached[pair_key(*p)].p_cur)
        for p in order
        if pair_key(*p) in cached
    }
    new_rows: list[PairProbeRow] = []
    for p in order:
        if p in probes:
            continue
        if (
            len(new_rows) >= PROBE_PAIRS_PER_RUN
            or time.monotonic() - started > PROBE_BUDGET_SECONDS
        ):
            break
        a, b = sides[p[0]].member, sides[p[1]].member
        pr = await probe_pair(
            (a.title, a.summary, a.feed_title),
            (b.title, b.summary, b.feed_title),
            config=config,
            model=probe_model,
        )
        probes[p] = pr
        new_rows.append(
            PairProbeRow(
                pair_key(*p),
                QUESTION_VERSION,
                probe_model,
                dict(pr.p_def) if pr.p_def else None,
                pr.p_cur,
            )
        )
    repo.put_pair_probes(new_rows)
    rows: list[PairJudgeV2ShadowRow] = []
    fresh = {r.pair_key for r in new_rows}  # 記録は初めて問うた回だけ (毎時の重複行を作らない)
    for p, pr in probes.items():
        if pair_key(*p) not in fresh:
            continue
        source = cands[p]
        p_old, ap_old = _old(inputs, sides, p, source, model_old)
        p_new = model_v2.probability(judge_v2.feature_vector(sides[p[0]], sides[p[1]], pr))
        rows.append(
            PairJudgeV2ShadowRow(
                p[0],
                p[1],
                inputs.item_of[p[0]],
                inputs.item_of[p[1]],
                source,
                p_old,
                ap_old,
                p_new,
                p_new >= model_v2.threshold,
            )
        )
    repo.record_pair_judge_v2_shadow(rows)
    summary: dict[str, object] = {
        "candidates": len(cands),
        "probed_new": len(new_rows),
        "recorded": len(rows),
        "approve_old": sum(r.approve_old for r in rows),
        "approve_new": sum(r.approve_new for r in rows),
        "new_only": sum(r.approve_new and not r.approve_old for r in rows),
        "old_only": sum(r.approve_old and not r.approve_new for r in rows),
        "elapsed_s": round(time.monotonic() - started, 1),
        "model_match": probe_model == model_v2.probe_model,
    }
    _log.info("pair_judge_v2_shadow", **summary)
    return summary
