# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""CT-04 台帳の結論文と根拠抜粋の食い違いを影で問う意味の関門 (``CLAIM_SUPPORT_PROBE``)。

向き・主体の取り違え (試みを成功と書く、否定を確認と書く等) は決定論の辞書では止められないため、
``semantic_gates`` に 3 択の logprob 判定 (支持 / 逆 / 不明) を影で足して測る。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from src.semantic_gates.runner import decide
from src.semantic_gates.spec import GateDecision, GateSpec
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import Step

if TYPE_CHECKING:
    from src.config_loader import AppConfig
    from src.semantic_gates.runner import Probe
    from src.semantic_gates.store import DecisionStore

MODE_ENV = "CLAIM_SUPPORT_PROBE"
SUPPORTED = "支持"
CONFLICT = "逆"
UNSTATED = "不明"
MAX_EXCERPTS = 8
MAX_EXCERPT_CHARS = 300

_TEMPLATE = (
    "台帳の結論文と、根拠の抜粋を比べてください。\n"
    "結論文: {claim}\n"
    "根拠の抜粋:\n{excerpts}\n\n"
    f"{SUPPORTED}: 誰が・誰に・何をしたか、試みか成功か、否定か確認かが、抜粋と同じ\n"
    f"{CONFLICT}: 主体と相手が入れ替わる、試みを成功と書く、否定を確認と書くなど、抜粋と食い違う\n"
    f"{UNSTATED}: 抜粋からは決められない"
)

CLAIM_SUPPORT = GateSpec(
    name="claim_support",
    step=Step.CLAIM_SUPPORT_JUDGE,
    template=_TEMPLATE,
    input_fields=("claim", "excerpts"),
    choices=(SUPPORTED, CONFLICT, UNSTATED),
    positive=CONFLICT,
    mode_env=MODE_ENV,
    on_unavailable="fail_open",
    unavailable_reason="影の記録だけ。使えないときは今の結論文のまま",
)


def format_excerpts(excerpts: Sequence[str]) -> str:
    """空でない抜粋を最大 MAX_EXCERPTS 件・各 MAX_EXCERPT_CHARS 字に切り詰めて並べる。"""
    cleaned = [e.strip()[:MAX_EXCERPT_CHARS] for e in excerpts if e and e.strip()]
    kept = cleaned[:MAX_EXCERPTS]
    return "\n".join(f"- {line}" for line in kept)


def claim_support_inputs(claim: str, excerpts: Sequence[str]) -> dict[str, str]:
    """問いの入力 (結論文と抜粋一覧)。"""
    return {"claim": (claim or "").strip(), "excerpts": format_excerpts(excerpts)}


async def judge_claim_support(
    revision_id: str,
    claim: str,
    excerpts: Sequence[str],
    *,
    config: AppConfig,
    store: DecisionStore,
    model: str | None = None,
    probe: Probe | None = None,
) -> GateDecision | None:
    """結論文と抜粋が食い違うか 1 回問う。抜粋や結論文が空なら問わずに ``None``。"""
    inputs = claim_support_inputs(claim, excerpts)
    if not inputs["claim"] or not inputs["excerpts"]:
        return None
    return await decide(
        CLAIM_SUPPORT,
        revision_id,
        inputs,
        config=config,
        store=store,
        model=model,
        probe=probe or probe_choice,
    )


__all__ = [
    "CLAIM_SUPPORT",
    "CONFLICT",
    "MAX_EXCERPTS",
    "MAX_EXCERPT_CHARS",
    "MODE_ENV",
    "SUPPORTED",
    "UNSTATED",
    "claim_support_inputs",
    "format_excerpts",
    "judge_claim_support",
]
