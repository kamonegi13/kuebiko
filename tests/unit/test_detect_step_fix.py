"""WF-2-02b: DETECT_CLAIM_STEP_FIX wiring tests."""

from __future__ import annotations

from typing import TypeVar

import pytest
from pydantic import BaseModel

from src.assessment.detect_step import DetectContext, detect_claim_step_fix_enabled
from src.tools.llm_client import LLMClient, LLMResponse
from src.tools.task_prefix import TaskPrefixClient

_T = TypeVar("_T", bound=BaseModel)


class _DummyLLM(LLMClient):
    def __init__(self, model: str = "kuebiko-sft:s27det28c") -> None:
        self._model = model
        self.seen_prompts: list[str] = []

    @property
    def model(self) -> str:
        return self._model

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        think: bool | None = None,
    ) -> LLMResponse:
        _ = (system, temperature, max_tokens, think)
        self.seen_prompts.append(prompt)
        return LLMResponse(text="", model=self._model)

    async def generate_structured(
        self,
        prompt: str,
        schema: type[_T],
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        think: bool | None = None,
        max_attempts: int = 2,
    ) -> _T:
        _ = (system, temperature, max_tokens, think, max_attempts)
        self.seen_prompts.append(prompt)
        return schema()


def _make_ctx(llm: LLMClient) -> DetectContext:
    return DetectContext(
        llm_input=[],
        detect_input=[],
        ml_scores={},
        ml_kinds={},
        entities_by_id={},
        sit_keys=[],
        art_keys={},
        repo=None,  # type: ignore[arg-type]
        store=None,  # type: ignore[arg-type]
        llm=llm,
        active_titles=[],
        pir_context=[],
        period_label="2026-12",
        now_iso="2026-12-30T00:00:00+00:00",
    )


@pytest.mark.asyncio
async def test_detect_claim_step_fix_default_off_keeps_legacy_unprefixed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.tools.model_tiers import Step

    monkeypatch.delenv("DETECT_CLAIM_STEP_FIX", raising=False)
    assert detect_claim_step_fix_enabled() is False
    raw = _DummyLLM(model="kuebiko-sft:s27det28c")
    wrapped = TaskPrefixClient(raw, Step.SYNTHESIS_DETECT)
    inp = _make_ctx(wrapped).decompose_inputs()
    assert inp.llm is wrapped
    await inp.llm.generate("cluster payload")
    # Legacy bug: SYNTHESIS_DETECT is in s27 untrained_steps so no prefix is attached.
    assert raw.seen_prompts == ["cluster payload"]


@pytest.mark.asyncio
async def test_detect_claim_step_fix_on_switches_to_detect_claim_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.tools.model_tiers import Step

    monkeypatch.setenv("DETECT_CLAIM_STEP_FIX", "1")
    assert detect_claim_step_fix_enabled() is True
    raw = _DummyLLM(model="kuebiko-sft:s27det28c")
    wrapped = TaskPrefixClient(raw, Step.SYNTHESIS_DETECT)
    inp = _make_ctx(wrapped).decompose_inputs()
    assert isinstance(inp.llm, TaskPrefixClient)
    await inp.llm.generate("cluster payload")
    assert raw.seen_prompts == ["[task: detect_claim]\ncluster payload"]
