"""WF-2-08b: OUTPUT_CAP_STRICT_RETRY step csv allowlist tests."""

from __future__ import annotations

from typing import TypeVar

import pytest
from pydantic import BaseModel

from src.tools.llm_client import (
    LLMClient,
    LLMResponse,
    LLMStructuredOutputError,
)
from src.tools.llm_truncation import current_probe
from src.tools.model_tiers import Step
from src.tools.provenance_client import ProvenanceClient, output_cap_strict_retry_steps

_T = TypeVar("_T", bound=BaseModel)


class _Out(BaseModel):
    value: str = ""


class _CapSimLLM(LLMClient):
    def __init__(self, cap_seq: list[bool]) -> None:
        self._cap_seq = list(cap_seq)
        self.temps: list[float] = []

    @property
    def model(self) -> str:
        return "kuebiko-sft:n21b_sft"

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        think: bool | None = None,
    ) -> LLMResponse:
        _ = (prompt, system, temperature, max_tokens, think)
        return LLMResponse(text="", model=self.model)

    async def generate_structured(
        self,
        prompt: str,
        schema: type[_T],
        system: str | None = None,
        temperature: float = 0.25,
        max_tokens: int = 4096,
        think: bool | None = None,
        max_attempts: int = 2,
    ) -> _T:
        _ = (prompt, system, max_tokens, think, max_attempts)
        self.temps.append(temperature)
        hit = self._cap_seq.pop(0) if self._cap_seq else False
        probe = current_probe()
        if probe is not None and hit:
            probe.hit_cap = True
        return schema.model_validate({"value": f"attempt-{len(self.temps)}"})


@pytest.mark.asyncio
async def test_strict_retry_enabled_for_digest_deep_dive_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OUTPUT_CAP_STRICT_RETRY", raising=False)
    assert output_cap_strict_retry_steps() == frozenset({"digest_deep_dive"})


@pytest.mark.asyncio
async def test_strict_retry_disabled_when_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OUTPUT_CAP_STRICT_RETRY", "off")
    assert output_cap_strict_retry_steps() == frozenset()
    inner = _CapSimLLM([True, False])
    client = ProvenanceClient(inner, Step.DIGEST_DEEP_DIVE)
    out = await client.generate_structured("p", _Out, temperature=0.25)
    assert out.value == "attempt-1"
    assert len(inner.temps) == 1


@pytest.mark.asyncio
async def test_strict_retry_retries_allowed_step_on_non_salvage_hit_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OUTPUT_CAP_STRICT_RETRY", "digest_deep_dive,event_news")
    inner = _CapSimLLM([True, False])
    client = ProvenanceClient(inner, Step.DIGEST_DEEP_DIVE)
    out = await client.generate_structured("p", _Out, temperature=0.25)
    assert out.value == "attempt-2"
    assert inner.temps == [0.25, pytest.approx(0.45)]


@pytest.mark.asyncio
async def test_strict_retry_raises_when_retry_still_hits_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OUTPUT_CAP_STRICT_RETRY", "digest_deep_dive")
    inner = _CapSimLLM([True, True])
    client = ProvenanceClient(inner, Step.DIGEST_DEEP_DIVE)
    with pytest.raises(LLMStructuredOutputError, match="output_cap_exceeded"):
        await client.generate_structured("p", _Out, temperature=0.25)
    assert len(inner.temps) == 2


@pytest.mark.asyncio
async def test_strict_retry_ignores_unlisted_step(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OUTPUT_CAP_STRICT_RETRY", "event_news")
    inner = _CapSimLLM([True, False])
    client = ProvenanceClient(inner, Step.DIGEST_DEEP_DIVE)
    out = await client.generate_structured("p", _Out, temperature=0.25)
    assert out.value == "attempt-1"
    assert len(inner.temps) == 1
