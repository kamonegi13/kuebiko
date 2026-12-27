"""LLM 呼び出しの来歴を文脈へ積む wrapper (M8 / LM-13)。

``_build_client_for_ref`` の直後 (``ThinkOnClient`` / ``TaskPrefixClient`` の内側) に置くことで、
課題の印 (`[task: ...]`) を付与した**実際に送信されるプロンプト**の SHA-256 と本文を捕捉する。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeVar

from pydantic import BaseModel

from src.tools.llm_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    MAX_STRUCTURED_ATTEMPTS,
    LLMClient,
    LLMResponse,
)
from src.tools.provenance import enter_call, exit_call

if TYPE_CHECKING:
    from src.tools.model_tiers import Step

_T = TypeVar("_T", bound=BaseModel)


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
        _prov, token = enter_call(
            prompt=prompt, system=system, model=self.model, step=self._step.value
        )
        try:
            return await self._inner.generate(
                prompt=prompt,
                system=system,
                temperature=temperature,
                max_tokens=max_tokens,
                think=think,
            )
        finally:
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
        _prov, token = enter_call(
            prompt=prompt, system=system, model=self.model, step=self._step.value
        )
        try:
            return await self._inner.generate_structured(
                prompt=prompt,
                schema=schema,
                system=system,
                temperature=temperature,
                max_tokens=max_tokens,
                think=think,
                max_attempts=max_attempts,
            )
        finally:
            exit_call(token)
