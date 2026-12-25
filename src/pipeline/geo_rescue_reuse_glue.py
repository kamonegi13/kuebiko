"""``filters._rescue_geopolitical`` と ``geo_rescue_reuse`` の接着 (鍵の組み立てと記録の可否)。

filters.py を太らせないための分離。記録してよい判定は「LLM が成功し、v2 が fallback に倒れず、
学習版を使う旗なら学習版が走った」ものだけ (flat に倒した・途中で諦めた判定を使い回さない)。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.pipeline.geo_rescue_reuse import (
    GeoRescueDecisionCache,
    RescueKeyParts,
    learned_model_sha,
    rescue_key,
)
from src.tools.model_tiers import Step, resolve_step_model

if TYPE_CHECKING:
    from src.pipeline.geo_rescue_v2 import V2Outcome
    from src.tools.article_model import Article
    from src.tools.article_triage import ArticleTriage, TriageDecision
    from src.tools.llm_client import LLMClient


def rescue_decision_key(
    article: Article,
    triage: ArticleTriage,
    *,
    rescue_llm: LLMClient,
    think: bool,
    prompt_mode: str,
) -> str:
    """判定を変えうる入力の全部から鍵を作る (v2・学習版は常時 ON)。"""
    from src.tools.article_triage import ArticleTriage as _Triage

    pir_prompt = ""
    if prompt_mode != "pir":
        pir_prompt = _Triage(rescue_llm, think=think, force_pir=True)._build_prompt(article)
    return rescue_key(
        RescueKeyParts(
            url=article.url or article.id,
            model=str(getattr(rescue_llm, "model", "")),
            flat_prompt=triage._build_prompt(article),
            pir_prompt=pir_prompt,
            prompt_mode=prompt_mode,
            v2_mode="1",
            learned_mode="1",
            learned_sha=learned_model_sha(),
            judge_model=resolve_step_model(Step.GEO_RESCUE_JUDGE),
            preview=triage._triage_content(article),
        )
    )


def is_recordable(decision: TriageDecision, outcome: V2Outcome | None) -> bool:
    """使い回してよい判定か。失敗・fallback・学習版が走らなかった判定は不可。"""
    if decision.error:
        return False
    if outcome is None:
        return True
    if outcome.fallback is not None:
        return False
    return outcome.learned_p is not None  # 学習版が失敗・時間切れで v2 の結果に倒れた


def record_rescue_decision(
    cache: GeoRescueDecisionCache | None,
    key: str | None,
    *,
    decision: TriageDecision,
    outcome: V2Outcome | None,
    rescued: bool,
    reason: str,
) -> None:
    if cache is None or key is None:
        return
    if is_recordable(decision, outcome):
        cache.put(key, rescued=rescued, reason=reason)
