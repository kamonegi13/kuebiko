# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""台帳 claim と見立ての向きの問い (``CLAIM_DIRECTION_PROBE``、2026-11-28、**shadow のみ**)。

``assessment/claim_guard`` の向きの語表 (``_DIRECTIONS`` / ``_NULL_DIRECTIONS`` / ``_DENIED_ASSERTION_RE`` /
``_NOT_ASSERTED_RE``) の置き換え。見立てのラベルと説明は ACH の ontology (``synthesis/grounded/hypotheses``、
定義の B 型) から取り、語の一覧を持たない。比べる値は語表の判定 (``direction_conflict``) で、本番の
関門 (``LEDGER_CLAIM_DIRECTION_GATE``) は変えない。

対象の見立て = 趨勢 (TREND_CORE) と閾値 (THRESHOLD_CORE) — 向きを持つ見立て。旗 ``CLAIM_DIRECTION_PROBE``
(``0`` / ``shadow`` / ``1``、コードの既定 0)。``1`` の適用は未実装 (shadow と同じ)。
適用するときは **語表 ∨ 問い** (どちらかが当たれば食い違い) の形にする: 11-28 の測定で未学習の問いは語表が拾う
「横ばいなのに悪化傾向は維持」を見落とし、語表は「水準を越えて」を取りこぼした (docs/semantic_gates_v1_result.md §4)。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.assessment.claim_guard import direction_conflict
from src.semantic_gates.runner import decide
from src.semantic_gates.spec import GateDecision, GateSpec
from src.synthesis.grounded.hypotheses import THRESHOLD_CORE, TREND_CORE, get_hypothesis
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import Step

if TYPE_CHECKING:
    from src.config_loader import AppConfig
    from src.semantic_gates.runner import Probe
    from src.semantic_gates.store import DecisionStore

CLAIM_DIRECTION_STEP = Step.CLAIM_DIRECTION_JUDGE
MODE_ENV = "CLAIM_DIRECTION_PROBE"
AGREE = "一致"
CONFLICT = "逆"
UNSTATED = "不明"
#: 語表が食い違いを検出しなかったときの比べる値 (語表は一致 / 不明を区別しない)
BASELINE_NO_CONFLICT = "-"
#: 向きを持つ見立て (ontology の SSoT から導く)
DIRECTIONAL_HYPOTHESES: frozenset[str] = frozenset(h.id for h in (*TREND_CORE, *THRESHOLD_CORE))

_TEMPLATE = (
    "台帳の見立てと、その答えの文の向きを比べてください。\n"
    "見立て: {label} — {description}\n"
    "答えの文: {claim}\n\n"
    f"{AGREE}: 答えの文は見立てと同じ向きを述べている\n"
    f"{CONFLICT}: 答えの文は見立てと逆の向きを述べる、または見立てを否定する "
    "(見立てが変化ありなのに変化の証拠が無い・据え置くと書く、見立てが変化なしなのに変化したと断定する)\n"
    f"{UNSTATED}: 答えの文は向きを述べていない"
)

CLAIM_DIRECTION = GateSpec(
    name="claim_direction",
    step=CLAIM_DIRECTION_STEP,
    template=_TEMPLATE,
    input_fields=("label", "description", "claim"),
    choices=(AGREE, CONFLICT, UNSTATED),
    positive=CONFLICT,
    mode_env=MODE_ENV,
    on_unavailable="fail_open",
    unavailable_reason=(
        "食い違いを見落とすと前回の claim が残るだけ (誤った書き直しより軽い)。問いが使えないときは"
        "語表の判定に戻す"
    ),
)


def direction_inputs(hypothesis_id: str, claim: str) -> dict[str, str] | None:
    """問いの入力。向きを持たない見立て・未知の id は ``None``。"""
    if hypothesis_id not in DIRECTIONAL_HYPOTHESES:
        return None
    hyp = get_hypothesis(hypothesis_id)
    if hyp is None:
        return None
    return {"label": hyp.label, "description": hyp.description, "claim": claim}


def word_table_baseline(hypothesis_id: str, claim: str) -> str:
    """語表の判定 (本番の関数)。食い違いなら ``逆``、それ以外は ``-``。"""
    return CONFLICT if direction_conflict(hypothesis_id, claim) else BASELINE_NO_CONFLICT


async def judge_claim_direction(
    revision_id: str,
    hypothesis_id: str,
    claim: str,
    *,
    config: AppConfig,
    store: DecisionStore,
    model: str | None = None,
    probe: Probe | None = None,
) -> GateDecision | None:
    """claim と見立ての向き。対象外の見立て・LLM が使えないときは ``None``。"""
    inputs = direction_inputs(hypothesis_id, claim)
    if inputs is None or not claim.strip():
        return None
    return await decide(
        CLAIM_DIRECTION,
        revision_id,
        inputs,
        config=config,
        store=store,
        baseline=word_table_baseline(hypothesis_id, claim),
        model=model,
        probe=probe or probe_choice,
    )


__all__ = [
    "AGREE",
    "BASELINE_NO_CONFLICT",
    "CLAIM_DIRECTION",
    "CLAIM_DIRECTION_STEP",
    "CONFLICT",
    "DIRECTIONAL_HYPOTHESES",
    "MODE_ENV",
    "UNSTATED",
    "direction_inputs",
    "judge_claim_direction",
    "word_table_baseline",
]
