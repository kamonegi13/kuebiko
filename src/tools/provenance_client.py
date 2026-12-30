"""LLM 呼び出しの来歴を文脈へ積む wrapper (M8 / LM-13)。

``_build_client_for_ref`` の直後 (``ThinkOnClient`` / ``TaskPrefixClient`` の内側) に置くことで、
課題の印 (`[task: ...]`) を付与した**実際に送信されるプロンプト**の SHA-256 と本文を捕捉する。
"""

from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING, TypeVar

from pydantic import BaseModel

from src.logging_config import get_logger
from src.tools import env
from src.tools.llm_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    MAX_STRUCTURED_ATTEMPTS,
    LLMClient,
    LLMResponse,
    LLMStructuredOutputError,
)
from src.tools.llm_truncation import current_probe, watch_truncation
from src.tools.provenance import current_budget, enter_call, exit_call
from src.tools.text_budget import CallOutcome, record_prompt_budget

if TYPE_CHECKING:
    from src.tools.model_tiers import Step

_log = get_logger(__name__)
_T = TypeVar("_T", bound=BaseModel)

OUTPUT_CAP_STRICT_RETRY_ENV = "OUTPUT_CAP_STRICT_RETRY"
_STRICT_RETRY_TEMP_DELTA = 0.2


def output_cap_strict_retry_steps() -> frozenset[str]:
    """``OUTPUT_CAP_STRICT_RETRY`` (csv) の step 名集合を返す (既定 ``digest_deep_dive``)。"""
    raw = env.flag(OUTPUT_CAP_STRICT_RETRY_ENV, "digest_deep_dive").strip()
    if not raw or raw.lower() in {"0", "off", "none"}:
        return frozenset()
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


class ProvenanceClient(LLMClient):
    """送信直前の prompt/system から来歴を作り ContextVar に置いて内側 client へ委譲する。"""

    def __init__(self, inner: LLMClient, step: Step) -> None:
        self._inner = inner
        self._step = step

    @property
    def model(self) -> str:
        return self._inner.model

    def with_step(self, step: Step) -> ProvenanceClient:
        """内側 client を共有したまま step 名だけ差し替えた wrapper を返す。"""
        return ProvenanceClient(self._inner, step)

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = DEFAULT_TEMPERATURE,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        think: bool | None = None,
    ) -> LLMResponse:
        prov, token = enter_call(
            prompt=prompt, system=system, model=self.model, step=self._step.value
        )
        existing_probe = current_probe()
        probe_cm = nullcontext(existing_probe) if existing_probe is not None else watch_truncation()
        hit_cap = False
        try:
            with probe_cm as probe:
                resp = await self._inner.generate(
                    prompt=prompt,
                    system=system,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    think=think,
                )
                hit_cap = bool(probe is not None and probe.hit_cap)
                return resp
        finally:
            record_prompt_budget(
                current_budget(),
                CallOutcome(
                    call_id=prov.call_id,
                    step=prov.step,
                    prompt_sha=prov.prompt_sha,
                    prompt_ref=prov.prompt_ref or "",
                    hit_output_cap=hit_cap,
                    salvage_used=False,
                ),
            )
            exit_call(token)

    async def generate_structured(
        self,
        prompt: str,
        schema: type[_T],
        system: str | None = None,
        temperature: float = DEFAULT_TEMPERATURE,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        think: bool | None = None,
        max_attempts: int = MAX_STRUCTURED_ATTEMPTS,
    ) -> _T:
        from src.tools.model_tiers import STEP_REGISTRY

        prov, token = enter_call(
            prompt=prompt, system=system, model=self.model, step=self._step.value
        )
        existing_probe = current_probe()
        was_salvaged = existing_probe.salvaged if existing_probe is not None else False
        probe_cm = nullcontext(existing_probe) if existing_probe is not None else watch_truncation()
        hit_cap = False
        salvage_used = False
        try:
            with probe_cm as probe:
                try:
                    result = await self._inner.generate_structured(
                        prompt=prompt,
                        schema=schema,
                        system=system,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        think=think,
                        max_attempts=max_attempts,
                    )
                finally:
                    hit_cap = bool(probe is not None and probe.hit_cap)
                if (
                    probe is not None
                    and probe.hit_cap
                    and not was_salvaged
                    and self._step.value in output_cap_strict_retry_steps()
                ):
                    _log.warning(
                        "llm_output_cap_strict_retry",
                        step=self._step.value,
                        max_tokens=max_tokens,
                    )
                    with watch_truncation() as retry_probe:
                        result = await self._inner.generate_structured(
                            prompt=prompt,
                            schema=schema,
                            system=system,
                            temperature=min(1.0, temperature + _STRICT_RETRY_TEMP_DELTA),
                            max_tokens=max_tokens,
                            think=think,
                            max_attempts=max_attempts,
                        )
                    hit_cap = bool(retry_probe.hit_cap)
                    if retry_probe.hit_cap:
                        raise LLMStructuredOutputError("output_cap_exceeded")
                    if retry_probe.salvaged:
                        spec = STEP_REGISTRY.get(self._step)
                        allow_salvage = spec.salvage if spec is not None else False
                        if not allow_salvage:
                            raise LLMStructuredOutputError("truncated")
                        salvage_used = True
                        _log.warning("llm_salvaged_used", step=self._step.value)
                    return result
                if probe is not None and probe.salvaged and not was_salvaged:
                    spec = STEP_REGISTRY.get(self._step)
                    allow_salvage = spec.salvage if spec is not None else False
                    if not allow_salvage:
                        raise LLMStructuredOutputError("truncated")
                    salvage_used = True
                    _log.warning("llm_salvaged_used", step=self._step.value)
                return result
        finally:
            record_prompt_budget(
                current_budget(),
                CallOutcome(
                    call_id=prov.call_id,
                    step=prov.step,
                    prompt_sha=prov.prompt_sha,
                    prompt_ref=prov.prompt_ref or "",
                    hit_output_cap=hit_cap,
                    salvage_used=salvage_used,
                ),
            )
            exit_call(token)
