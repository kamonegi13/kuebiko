"""WF-0b-03: precise_search (planner + reranker) 5-Slot 移行と 2 段分割 rerank のテスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TypeVar

import pytest
from pydantic import BaseModel

from src.search.models import LlmQueryPlan, RerankItem, RerankOutput
from src.search.planner import plan_query
from src.search.reranker import rerank
from src.storage.records import ArticleRecord
from src.tools.citation_contract import END_DATA_MARKER
from src.tools.llm_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    MAX_STRUCTURED_ATTEMPTS,
    LLMClient,
    LLMResponse,
)

_T = TypeVar("_T", bound=BaseModel)


def _art(idx: int) -> ArticleRecord:
    return ArticleRecord(
        run_id=1,
        article_id=f"art-{idx:03d}",
        title=f"Article {idx}",
        url=f"https://example.invalid/{idx}",
        category="apt",
        status="posted",
        importance="high",
        summary=f"記事 {idx} の要約です。" * 10,
        published_at=datetime(2026, 12, 30, tzinfo=UTC),
    )


class _RerankFakeLLM(LLMClient):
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
        if schema is LlmQueryPlan:
            return schema.model_validate(LlmQueryPlan(semantic_query="q", keywords=["k"]))
        # 1-based [1]..[N] の各候補に index に応じたスコアを返す
        import re

        nums = [int(m) for m in re.findall(r"^\[(\d+)\]", prompt, re.MULTILINE)]
        items = [RerankItem(index=n, score=float(10 - (n % 10)), reason=f"r{n}") for n in nums]
        return schema.model_validate(RerankOutput(items=items))


@pytest.mark.asyncio
async def test_planner_v2_uses_five_slot_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEARCH_ENVELOPE_V2", "1")
    llm = _RerankFakeLLM()
    plan = await plan_query(llm, "中国の通信網侵入")
    assert plan is not None
    assert llm.prompts[0].index("JSON で出力") < llm.prompts[0].index("クエリ: 中国の通信網侵入")


@pytest.mark.asyncio
async def test_reranker_v2_converts_one_based_to_zero_based(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SEARCH_ENVELOPE_V2", "1")
    monkeypatch.setenv("SEARCH_RERANK_CHUNKED", "0")
    llm = _RerankFakeLLM()
    arts = [_art(i) for i in range(5)]

    out = await rerank(llm, "APT", arts)
    assert out is not None
    assert END_DATA_MARKER in llm.prompts[0]
    assert "[1] Article 0" in llm.prompts[0]
    assert "[0]" not in llm.prompts[0]
    # service.py:150 互換の 0-based (0..4) で返ること
    assert sorted(it.index for it in out.items) == [0, 1, 2, 3, 4]


@pytest.mark.asyncio
async def test_reranker_two_stage_chunked_20x3_to_24(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEARCH_ENVELOPE_V2", "1")
    monkeypatch.setenv("SEARCH_RERANK_CHUNKED", "1")
    llm = _RerankFakeLLM()
    arts = [_art(i) for i in range(60)]

    out = await rerank(llm, "APT", arts)
    assert out is not None
    # 3 チャンク (20×3) + 最終 24 件 rerank = 計 4 回呼出
    assert len(llm.prompts) == 4
    assert len(out.items) == 24
    # すべての index が元の 0..59 の範囲で重複なし
    idxs = [it.index for it in out.items]
    assert len(set(idxs)) == 24
    assert all(0 <= i < 60 for i in idxs)
