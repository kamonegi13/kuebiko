"""意味の関門の判定を 1 件行う共通の経路 (2026-11-28)。

記録があれば使い回し、無ければ ``decision_probe.probe_choice`` を 1 回当てて記録する。
モデルは step の割当 (``model_tiers``) から、probe の形式は ``probe_format_for(step)`` から、
しきい値は ``probe_thresholds.json`` (モデル × 形式 × step) から引く。影の記録は 1 イベント
``semantic_gate_shadow`` (本文・題・claim の文は出さない)。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from src.logging_config import get_logger
from src.semantic_gates.spec import THRESHOLD_QUESTION, GateDecision, GateSpec, input_sha, label_for
from src.semantic_gates.store import DecisionStore
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import resolve_step_model
from src.tools.probe_format import probe_format_for
from src.tools.probe_thresholds import probe_threshold

if TYPE_CHECKING:
    from src.config_loader import AppConfig

_log = get_logger(__name__)

SHADOW_EVENT = "semantic_gate_shadow"
UNAVAILABLE_EVENT = "semantic_gate_unavailable"
_PROB_DIGITS = 4

Probe = Callable[..., Awaitable[dict[str, float] | None]]


def _log_decision(d: GateDecision) -> None:
    _log.info(
        SHADOW_EVENT,
        gate=d.gate,
        subject_id=d.subject_id,
        label=d.label,
        baseline=d.baseline,
        agree=None if d.baseline is None else d.baseline == d.label,
        probs={k: round(v, _PROB_DIGITS) for k, v in d.probs.items()},
        calibrated=d.calibrated,
        model=d.model,
        probe_format=d.probe_format,
        cached=d.cached,
    )


async def decide(
    spec: GateSpec,
    subject_id: str,
    inputs: Mapping[str, str],
    *,
    config: AppConfig,
    store: DecisionStore,
    baseline: str | None = None,
    model: str | None = None,
    probe: Probe = probe_choice,
) -> GateDecision | None:
    """判定 1 件。LLM が使えない (外部割当・通信失敗・選択肢なし) ときは ``None``
    (呼び手は ``spec.on_unavailable`` に従う)。"""
    resolved = model or resolve_step_model(spec.step)
    fmt = probe_format_for(spec.step.value)
    version = spec.question_version
    isha = input_sha(spec, inputs)
    hit = store.get(spec.name, subject_id, isha, resolved, fmt, version)
    if hit is not None:
        decision = replace(hit, baseline=baseline)
        _log_decision(decision)
        return decision
    probs: dict[str, Any] | None = await probe(
        spec.step, spec.question(inputs), spec.choices, config=config, model=resolved
    )
    if probs is None:
        _log.warning(UNAVAILABLE_EVENT, gate=spec.name, subject_id=subject_id, model=resolved)
        return None
    threshold = probe_threshold(resolved, spec.step, THRESHOLD_QUESTION, probe_format=fmt)
    label, calibrated = label_for(spec, probs, threshold)
    decision = GateDecision(
        gate=spec.name,
        subject_id=subject_id,
        label=label,
        probs={k: float(v) for k, v in probs.items()},
        calibrated=calibrated,
        model=resolved,
        probe_format=fmt,
        question_version=version,
        baseline=baseline,
    )
    store.put(decision, isha)
    _log_decision(decision)
    return decision


__all__ = ["SHADOW_EVENT", "UNAVAILABLE_EVENT", "decide"]
