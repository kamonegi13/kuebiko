# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の 1 経路の判定を統合の本番の判断に使う (``EVENTNEWS_ONE_PATH=1``、段 1 = 統合のみ、2026-12-12)。

計画: 今の統合の計画 (ML のみの ``plan_for``、適用はしない) を計算したあと、同じ入力で
``identity_decide.decide`` (問い v3 + RF・承認を要する形・範囲の除外) が事象の組を判定し、
承認した組を ``MergeLink`` にして、勧告のハブ・焦点の照合・時間差・期間・閉包の関門を今の設定のまま当て、
``merge.groups_from_links`` で群にする。**置き換え** (今の計画との AND / OR ではない)。
今の計画は件数の比較 (legacy_only / one_path_only / both) のためにだけ使う。

確率が取れない組 (問いの失敗・予算切れ) は採点しない (取れた組だけで判定、取れなければ結ばず次の回へ)。
次の場合は run 全体を今の経路に戻し、ログ ``eventnews_one_path_fallback`` に理由を出す:
モデルが読めない / 問いのモデルが学習時と違う / この回の問いの失敗率が 50% 以上 (問うた数 5 以上)。
範囲 (記事の範囲) は ``roundup_only_provider`` だけ。毎時の参加 (hourly) は段 2 で、この旗は触れない
(``EVENTNEWS_ONE_PATH_SCOPE`` は読むだけで、段 1 は ``merge`` と ``all`` を区別しない)。
"""

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from src.eventnews import judge_v3
from src.eventnews.article_scope import ArticleScope, roundup_only_provider
from src.eventnews.cos_window import cos_window_pairs
from src.eventnews.hub_split import build_hub_split_check
from src.eventnews.identity_decide import Decision, decide, select_pairs
from src.eventnews.merge import VetoedLink, groups_from_links
from src.eventnews.one_path_plan import (
    EventDecision,
    closure_gaps,
    cos_matrix_free,
    edge_gate,
    gate_links,
    merge_links,
    rank_event_pairs,
)
from src.eventnews.pair_probe_v3 import probe_pair_v3
from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository
from src.ui.services.eventnews_focus_job import GATE_OFF, GATE_ON, build_link_veto, focus_gate_mode
from src.ui.services.eventnews_merge_cannot_link import log_cannot_link, log_closure_gates
from src.ui.services.eventnews_merge_decisions import SOURCE_ONE_PATH
from src.ui.services.eventnews_merge_flags import (
    HUB_SPLIT_OFF,
    HUB_SPLIT_ON,
    bulletin_bridge_gate_enabled,
    closure_recheck_mode,
    cve_gate_enabled,
    hub_gate_enabled,
    hub_split_mode,
    max_gap,
    report_periods_of,
)
from src.ui.services.one_path_common import (
    Pair,
    members_by_item,
    new_first,
    ordered,
    probe_pairs,
)
from src.ui.services.one_path_shadow import production_merges

_log = get_logger(__name__)

MODE_ENV = "EVENTNEWS_ONE_PATH"
SCOPE_ENV = "EVENTNEWS_ONE_PATH_SCOPE"
SCOPE_MERGE = "merge"
SCOPE_ALL = "all"
RECENT_HOURS = 24
#: この回の問いの失敗率がこれ以上 (問うた数が ``FALLBACK_MIN_ASKED`` 以上) なら今の経路に戻す
FALLBACK_FAILURE_RATE = 0.5
FALLBACK_MIN_ASKED = 5


def mode() -> str:
    """``0`` (既定) / ``shadow`` / ``1``。読めない値 (``on`` / ``true`` を含む) は 0。"""
    raw = os.environ.get(MODE_ENV, "0").strip().lower()
    return raw if raw in ("shadow", "1") else "0"


def scope() -> str:
    """``merge`` (既定) / ``all`` (段 2 で毎時の参加も 1 経路にする)。読めない値は merge。"""
    raw = os.environ.get(SCOPE_ENV, SCOPE_MERGE).strip().lower()
    return SCOPE_ALL if raw == SCOPE_ALL else SCOPE_MERGE


def failure_rate_exceeded(asked: int, failed: int) -> bool:
    return asked >= FALLBACK_MIN_ASKED and failed / asked >= FALLBACK_FAILURE_RATE


def _fallback(legacy: Any, reason: str) -> Any:
    """今の計画に戻す。理由はログと計画の ``one_path_status`` (段の要約) に残す。"""
    _log.warning("eventnews_one_path_fallback", reason=reason)
    return replace(legacy, one_path_status=f"fallback:{reason}")


def _legacy_counts(legacy: Any, one_path_pairs: set[Pair]) -> dict[str, int]:
    """今の計画 (群の中の事象の組) と 1 経路の計画の組の違い。"""
    old = production_merges(legacy.groups)
    return {
        "legacy_only": len(old - one_path_pairs),
        "one_path_only": len(one_path_pairs - old),
        "both": len(old & one_path_pairs),
    }


async def plan_one_path_merge(repo: RunHistoryRepository, legacy: Any) -> Any:
    """1 経路の判定で統合の計画を立てる。使えない・失敗したときは ``legacy`` をそのまま返す。

    ``legacy`` は ``eventnews_merge_job.plan_for`` の結果 (適用しない)。例外は呼び手が握る。
    """
    inputs = legacy.inputs
    if legacy.skipped:
        return _fallback(legacy, f"legacy_skipped:{legacy.skipped}")
    if inputs is None:
        return _fallback(legacy, "no_inputs")
    model = judge_v3.load_model()
    if model is None:
        return _fallback(legacy, "model_missing")
    from src.config_loader import load_app_config
    from src.tools.model_tiers import Step, resolve_step_model
    from src.ui.services.pair_judge_v2_shadow import _candidates, _sides

    probe_model = resolve_step_model(Step.PAIR_JUDGE)
    if probe_model != model.probe_model:
        return _fallback(legacy, "probe_model_mismatch")
    started = time.monotonic()
    sides = _sides(repo, inputs)
    scopes: Mapping[str, ArticleScope] = roundup_only_provider(
        {a: s.kind for a, s in sides.items()}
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
    cos_of = cos_matrix_free({a: s.vector for a, s in sides.items()})
    members = members_by_item(sides, inputs.item_of)
    event_pairs = [
        e
        for e in rank_event_pairs(cands, inputs.item_of, cos_of)
        if e[0] in members and e[1] in members
    ]
    selected = {
        e: select_pairs(members[e[0]], members[e[1]], cos_of=cos_of, scopes=scopes)
        for e in event_pairs
    }
    needed = _grouped_by_new_article(
        sides, list(dict.fromkeys(ordered(p) for e in event_pairs for p in selected[e]))
    )
    result = await probe_pairs(
        repo,
        sides,
        needed,
        model=probe_model,
        config=load_app_config(),
        started=started,
        probe_fn=probe_pair_v3,
        score_failures=False,
    )
    if failure_rate_exceeded(result.asked, result.failed):
        return _fallback(legacy, f"probe_failure_rate:{result.failed}/{result.asked}")
    scores: dict[Pair, float] = {
        o: model.probability(judge_v3.feature_vector_v3(sides[o[0]], sides[o[1]], pr))
        for o, pr in result.probes.items()
        if pr.p_def
    }

    def p_same_of(a: str, b: str) -> float | None:
        return scores.get(ordered((a, b)))

    decisions: list[EventDecision] = [
        (
            x,
            y,
            decide(
                members[x],
                members[y],
                cos_of=cos_of,
                p_same_of=p_same_of,
                scopes=scopes,
                tau=model.tau,
            ),
        )
        for x, y in event_pairs
    ]
    return _build_plan(legacy, decisions, scores, result.asked, result.failed, started)


def _grouped_by_new_article(sides: Mapping[str, Any], needed: list[Pair]) -> list[Pair]:
    """同じ新しい記事の問いを続けて当てる (先頭の KV を使い回せる)。群の順は先に出た順 (優先度)。"""
    groups: dict[str, list[Pair]] = {}
    for p in needed:
        groups.setdefault(new_first(sides, *p)[0], []).append(p)
    return [p for g in groups.values() for p in g]


def _build_plan(
    legacy: Any,
    decisions: list[EventDecision],
    scores: Mapping[Pair, float],
    asked: int,
    failed: int,
    started: float,
) -> Any:
    """承認した組に統合の関門を当て、群にして計画へ (今の ``plan_for`` と同じ設定を読む)。"""
    from src.ui.services.eventnews_merge_job import _members_of

    inputs = legacy.inputs
    gate_mode, split_mode, closure_mode = (
        focus_gate_mode(),
        hub_split_mode(),
        closure_recheck_mode(),
    )
    members_of = _members_of(inputs)
    link_veto = None if gate_mode == GATE_OFF else build_link_veto(members_of, legacy.org_alias)
    vetoed: list[VetoedLink] = []
    splits: list[VetoedLink] = []
    closure_vetoes: list[VetoedLink] = []
    blocked: list[VetoedLink] = []
    links = merge_links(
        decisions,
        edge_ok=edge_gate(
            {aid: m.anchor_ts for aid, m in inputs.members.items()},
            max_gap(),
            report_periods_of(inputs),
            item_of=inputs.item_of,
            entities=inputs.entities,
            cve_disjoint=cve_gate_enabled(),
            bulletin_bridge=bulletin_bridge_gate_enabled(),
            hub_gate=hub_gate_enabled(),
        ),
    )
    links = gate_links(
        links,
        hub_split=None if split_mode == HUB_SPLIT_OFF else build_hub_split_check(members_of),
        hub_split_enforce=split_mode == HUB_SPLIT_ON,
        hub_split_out=splits,
        link_veto=link_veto,
        veto_enforce=gate_mode == GATE_ON,
        vetoed_out=vetoed,
    )
    groups = groups_from_links(
        item_of=inputs.item_of,
        first_seen=inputs.first_seen,
        links=links,
        link_veto=link_veto,
        closure_recheck=closure_mode != "0",
        closure_enforce=closure_mode == "1",
        closure_out=closure_vetoes,
        cannot_link=legacy.cannot_link,
        link_priority=lambda lk: max((scores.get(ordered(e), 0.0) for e in lk.edges), default=0.0),
        cannot_link_out=blocked,
    )
    vetoed.extend(v for v in closure_vetoes if v.enforced)
    log_closure_gates([], closure_vetoes)
    log_cannot_link(blocked, len(legacy.cannot_link), route="one_path")
    plan = replace(
        legacy,
        groups=tuple(groups),
        pairs_scored=len(scores),
        pairs_approved=len(links),
        probas=dict(scores),
        frequent_pairs=frozenset(),
        vetoes=tuple(vetoed),
        hub_splits=tuple(splits),
        cannot_link_blocked=tuple(blocked),
        edge_source=SOURCE_ONE_PATH,
        one_path_status="applied",
    )
    _log.info(
        "eventnews_one_path_applied",
        decisions=len(decisions),
        joined=sum(1 for _, _, d in decisions if d.join),
        incomplete=sum(1 for _, _, d in decisions if _incomplete(d)),
        links=len(links),
        groups=len(groups),
        closure_gaps=closure_gaps(groups),
        probes_asked=asked,
        probes_failed=failed,
        elapsed_s=round(time.monotonic() - started, 1),
        **_legacy_counts(legacy, production_merges(groups)),
    )
    return plan


async def plan_or_legacy(repo: RunHistoryRepository, legacy: Any) -> Any:
    """``plan_one_path_merge`` の失敗は握って今の計画を返す (1 経路の失敗で統合の段を止めない)。"""
    try:
        return await plan_one_path_merge(repo, legacy)
    except Exception as e:  # noqa: BLE001 — 補助の経路。今の計画に戻す
        _log.error("eventnews_one_path_failed", error_type=type(e).__name__)
        return replace(legacy, one_path_status="failed")


def _incomplete(d: Decision) -> bool:
    return d.n_selected > 0 and not d.complete
