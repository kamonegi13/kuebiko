"""WF-0b-02b: selector_proposal (_source_html_preview) の単体テスト。"""

from __future__ import annotations

from typing import TypeVar

import pytest
from pydantic import BaseModel

from src.tools.citation_contract import END_DATA_MARKER
from src.tools.llm_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    MAX_STRUCTURED_ATTEMPTS,
    LLMClient,
    LLMResponse,
)
from src.ui.api import _source_html_preview as preview

_T = TypeVar("_T", bound=BaseModel)


class _CapLLM(LLMClient):
    def __init__(self) -> None:
        self.prompts: list[str] = []

    @property
    def model(self) -> str:
        return "gemma4:26b"

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = DEFAULT_TEMPERATURE,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        think: bool | None = None,
    ) -> LLMResponse:
        return LLMResponse(text="", model=self.model)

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
        self.prompts.append(prompt)
        return schema.model_validate(
            {
                "article_link_selector": "article a.post",
                "title_selector": "",
                "rationale": "記事カード内のリンクを抽出。",
            }
        )


@pytest.mark.asyncio
async def test_preview_html_listing_v2_envelope_and_legacy_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html = (
        "<html><head><title>Advisory Feed</title></head><body><main>"
        '<article><a class="post" href="/post/1">Security Advisory 1</a></article>'
        "</main></body></html>"
    )
    monkeypatch.setattr(preview, "fetch_text", lambda url, timeout: (200, html, {}, "httpx"))
    llm = _CapLLM()
    monkeypatch.setattr("src.tools.model_tiers.build_llm_for", lambda *a, **k: llm)

    # 既定 0: 従来プロンプト (END_DATA_MARKER なし)
    monkeypatch.setenv("SELECTOR_PROPOSAL_ENVELOPE_V2", "0")
    cand_v1 = await preview.preview_html_listing("https://example.invalid/news", hint="advisories")
    assert cand_v1.preview_articles[0].title == "Security Advisory 1"
    assert END_DATA_MARKER not in llm.prompts[-1]

    # 1: 5-Slot PromptEnvelope (静的 task/制約先頭 -> 入力 HTML -> END_DATA_MARKER)
    monkeypatch.setenv("SELECTOR_PROPOSAL_ENVELOPE_V2", "1")
    cand_v2 = await preview.preview_html_listing("https://example.invalid/news", hint="advisories")
    assert cand_v2.preview_articles[0].title == "Security Advisory 1"
    p2 = llm.prompts[-1]
    assert END_DATA_MARKER in p2
    assert (
        p2.index("## task")
        < p2.index("## 制約")
        < p2.index("## 入力 HTML")
        < p2.index(END_DATA_MARKER)
    )
