"""``filters._rescue_geopolitical`` と ``geo_rescue_reuse`` の接着 (鍵の組み立てと記録の可否)。

filters.py を太らせないための分離。記録してよい判定は「LLM が成功し、v2 が fallback に倒れず、
学習版を使う旗なら学習版が走った」ものだけ (flat に倒した・途中で諦めた判定を使い回さない)。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.logging_config import get_logger
from src.pipeline.geo_rescue_learned import learned_mode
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

_log = get_logger(__name__)


def rescue_decision_key(
    article: Article,
    triage: ArticleTriage,
    *,
    rescue_llm: LLMClient,
    think: bool,
    prompt_mode: str,
    v2_mode: str,
) -> str:
    """判定を変えうる入力の全部から鍵を作る (v2 を使わないときは pir の prompt を含めない)。"""
    from src.tools.article_triage import ArticleTriage as _Triage

    pir_prompt = ""
    if v2_mode != "0" and prompt_mode != "pir":
        pir_prompt = _Triage(rescue_llm, think=think, force_pir=True)._build_prompt(article)
    return rescue_key(
        RescueKeyParts(
            url=article.url or article.id,
            model=str(getattr(rescue_llm, "model", "")),
            flat_prompt=triage._build_prompt(article),
            pir_prompt=pir_prompt,
            prompt_mode=prompt_mode,
            v2_mode=v2_mode,
            learned_mode=learned_mode(),
            learned_sha=learned_model_sha(),
            judge_model=resolve_step_model(Step.GEO_RESCUE_JUDGE) if v2_mode != "0" else "",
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
    mode = learned_mode()
    if mode == "1" and outcome.learned_p is None:
        return False  # 学習版が失敗・時間切れで v2 の結果に倒れた
    # union は v2 が救った行では学習版を走らせない (learned_p なしが正常)
    return not (mode == "union" and not outcome.rescued and outcome.learned_p is None)


def record_rescue_decision(
    cache: GeoRescueDecisionCache | None,
    key: str | None,
    *,
    article_id: str,
    decision: TriageDecision,
    outcome: V2Outcome | None,
    rescued: bool,
    reason: str,
    reuse: str,
) -> None:
    if cache is None or key is None:
        return
    if reuse == "shadow":
        prior = cache.get(key)
        if prior is not None:
            _log.info(
                "geo_rescue_reuse_shadow",
                article_id=article_id,
                agree=prior.rescued == rescued,
                cached=prior.rescued,
                fresh=rescued,
            )
    if is_recordable(decision, outcome):
        cache.put(key, rescued=rescued, reason=reason)
