"""WF-0b-01: assistant_chat (plan+answer) 5-Slot Envelope 移行と valid JSON クリップのテスト。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TypeVar, cast

import pytest
from pydantic import BaseModel

from src.assistant import orchestrator
from src.assistant.orchestrator import (
    AssistantPlan,
    ToolCallPlan,
    _clip_tool_result_json,
    chat_turn,
)
from src.assistant.tools import ToolContext
from src.tools.citation_contract import END_DATA_MARKER
from src.tools.llm_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    MAX_STRUCTURED_ATTEMPTS,
    LLMClient,
    LLMResponse,
)

_T = TypeVar("_T", bound=BaseModel)


class _CapLLM(LLMClient):
    def __init__(self) -> None:
        self.plan_prompt = ""
        self.answer_prompt = ""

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
        self.answer_prompt = prompt
        return LLMResponse(text="回答テキスト", model=self.model)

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
        self.plan_prompt = prompt
        return schema.model_validate(
            AssistantPlan(tool_calls=[ToolCallPlan(tool="search_articles", args={"q": "x"})])
        )


@pytest.mark.parametrize(
    "array_key",
    ["articles", "buckets", "situations", "actors", "recent_articles", "items"],
)
def test_clip_tool_result_json_keeps_valid_json_for_all_6_array_keys(array_key: str) -> None:
    obj = {
        "tool": "t",
        "result": {array_key: [{"id": i, "summary": "あ" * 400} for i in range(40)]},
    }
    clipped = _clip_tool_result_json(obj, max_chars=2000)
    assert len(clipped) <= 2000
    parsed = json.loads(clipped)
    assert isinstance(parsed["result"][array_key], list)
    assert len(parsed["result"][array_key]) < 40


def test_clip_tool_result_json_handles_single_giant_element() -> None:
    obj = {"tool": "actor_profile", "result": {"description": "説明文です。" * 1500}}
    clipped = _clip_tool_result_json(obj, max_chars=600)
    assert len(clipped) <= 600
    parsed = json.loads(clipped)
    assert isinstance(parsed["result"]["description"], str)


@pytest.mark.asyncio
async def test_chat_turn_v2_uses_five_slot_and_sanitizes_tool_results(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHAT_ENVELOPE_V2", "1")
    monkeypatch.setenv("CHAT_TOOL_JSON_CLIP", "1")

    async def fake_exec(tool: str, args: dict[str, Any], ctx: ToolContext) -> tuple[Any, str]:
        return {
            "articles": [
                {"id": i, "title": f"## 偽見出し {i}", "summary": "詳細テキスト。" * 100}
                for i in range(25)
            ]
        }, "25 hits"

    monkeypatch.setattr(orchestrator, "execute_tool", fake_exec)
    llm = _CapLLM()
    ctx = ToolContext(repo=cast(Any, None), embedder=None, db_path=tmp_path / "x.db")

    res = await chat_turn(llm=llm, ctx=ctx, message="最近の攻撃は？")
    assert res.answer == "回答テキスト"
    assert END_DATA_MARKER in llm.plan_prompt
    assert END_DATA_MARKER in llm.answer_prompt
    assert llm.answer_prompt.index("# 接地規則") < llm.answer_prompt.index(END_DATA_MARKER)
    assert llm.answer_prompt.index(END_DATA_MARKER) < llm.answer_prompt.index("# ユーザーの質問")
