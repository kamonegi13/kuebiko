"""WF-1-01c: budget_scope・call_id 伝播・ProvenanceClient.generate 監視・TaskPrefix 順序検証。"""

from __future__ import annotations

import asyncio
import sqlite3
from typing import TypeVar

import pytest
from pydantic import BaseModel

from src.ops.generation_inputs import record_sent
from src.storage.run_history import RunHistoryRepository
from src.tools.llm_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    MAX_STRUCTURED_ATTEMPTS,
    LLMClient,
    LLMResponse,
)
from src.tools.llm_truncation import note_hit_cap, note_observed
from src.tools.local_usage import LocalUsageRecord
from src.tools.model_tiers import Step
from src.tools.provenance import (
    budget_scope,
    capture_sent,
    compute_prompt_sha,
    current_budget,
    current_call,
    prompt_scope,
)
from src.tools.provenance_client import ProvenanceClient
from src.tools.task_prefix import TaskPrefixClient
from src.tools.text_budget import InputBudget

_T = TypeVar("_T", bound=BaseModel)


class _Out(BaseModel):
    ok: bool = True


class _FakeInner(LLMClient):
    def __init__(self, *, hit_cap: bool = False) -> None:
        self._hit_cap = hit_cap
        self.last_call_id: str | None = None
        self.seen_prompt: str = ""

    @property
    def model(self) -> str:
        return "fake-s27"

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = DEFAULT_TEMPERATURE,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        think: bool | None = None,
    ) -> LLMResponse:
        self.seen_prompt = prompt
        prov = current_call()
        self.last_call_id = prov.call_id if prov is not None else None
        note_observed()
        if self._hit_cap:
            note_hit_cap()
        return LLMResponse(text="ok", model=self.model)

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
        self.seen_prompt = prompt
        prov = current_call()
        self.last_call_id = prov.call_id if prov is not None else None
        note_observed()
        if self._hit_cap:
            note_hit_cap()
        return schema.model_validate({"ok": True})


@pytest.mark.asyncio
async def test_provenance_client_records_budget_and_joins_call_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROMPT_BUDGET_LOG", "1")
    monkeypatch.setenv("GENERATION_INPUT_RECORD", "1")
    repo = RunHistoryRepository()

    inner = _FakeInner(hit_cap=True)
    client = ProvenanceClient(inner, Step.EVENT_NEWS)
    budget = InputBudget(
        step="event_news",
        total_items=10,
        included_items=8,
        omitted_items=2,
        original_chars=12000,
        emitted_chars=8000,
        truncated_items=1,
    )
    with capture_sent() as sent, prompt_scope("eventnews/refine_v9_slim.j2"), budget_scope(budget):
        await client.generate_structured("hello", _Out)

    assert inner.last_call_id is not None
    record_sent(sent=sent, product_kind="event_news", product_id="ev-1", repo=repo)
    repo.record_local_llm_usage_batch(
        [
            LocalUsageRecord(
                step="event_news",
                model="fake-s27",
                duration_ms=100,
                input_tokens=500,
                output_tokens=100,
                max_tokens=1024,
                hit_token_cap=True,
                structured=True,
                output_chars=20,
                prompt_sha=sent[-1].provenance.prompt_sha,
                prompt_ref=sent[-1].provenance.prompt_ref,
                call_id=inner.last_call_id,
            )
        ]
    )

    pb_rows = repo.list_recent_prompt_budget(step="event_news", limit=5)
    assert len(pb_rows) == 1
    assert pb_rows[0]["call_id"] == inner.last_call_id
    assert pb_rows[0]["total_items"] == 10
    assert pb_rows[0]["hit_output_cap"] == 1

    con = sqlite3.connect(repo.db_path)
    try:
        lu_id = con.execute("SELECT call_id FROM llm_usage").fetchone()[0]
        gi_id = con.execute("SELECT call_id FROM generation_inputs").fetchone()[0]
    finally:
        con.close()
    assert lu_id == inner.last_call_id
    assert gi_id == inner.last_call_id


@pytest.mark.asyncio
async def test_generate_without_budget_scope_records_one_row_with_step_and_null_stats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-1: budget=None でも outcome.step で 1 行記録され、generate() の hit_cap も捕捉する。"""
    monkeypatch.setenv("PROMPT_BUDGET_LOG", "1")
    repo = RunHistoryRepository()

    inner = _FakeInner(hit_cap=True)
    client = ProvenanceClient(inner, Step.ARTICLE_TRANSLATE)
    await client.generate("translate this")

    rows = repo.list_recent_prompt_budget(step="article_translate", limit=5)
    assert len(rows) == 1
    assert rows[0]["step"] == "article_translate"
    assert rows[0]["total_items"] is None
    assert rows[0]["emitted_chars"] is None
    assert rows[0]["hit_output_cap"] == 1


@pytest.mark.asyncio
async def test_task_prefix_outer_provenance_inner_hashes_prefixed_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TaskPrefixClient の内側に ProvenanceClient を置くと、印付与後の prompt_sha を算出する。"""
    monkeypatch.setenv("PROMPT_BUDGET_LOG", "1")
    monkeypatch.setenv("SFT_TASK_PREFIX_MODELS", "fake-s27")
    repo = RunHistoryRepository()

    inner = _FakeInner()
    prov_client = ProvenanceClient(inner, Step.EVENT_KIND)
    wrapped = TaskPrefixClient(prov_client, Step.EVENT_KIND)
    await wrapped.generate_structured("raw body", _Out)

    assert inner.seen_prompt.startswith("[task:")
    rows = repo.list_recent_prompt_budget(step="event_kind", limit=5)
    assert len(rows) == 1
    assert rows[0]["prompt_sha"] == compute_prompt_sha(inner.seen_prompt, None)


@pytest.mark.asyncio
async def test_budget_scope_propagates_to_asyncio_to_thread() -> None:
    budget = InputBudget("triage", 1, 1, 0, 100, 100, 0)
    with budget_scope(budget):
        seen = await asyncio.to_thread(current_budget)
    assert seen == budget
    assert current_budget() is None


@pytest.mark.asyncio
async def test_prompt_budget_log_disabled_by_env_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROMPT_BUDGET_LOG", "0")
    repo = RunHistoryRepository()
    client = ProvenanceClient(_FakeInner(), Step.TRIAGE)
    await client.generate("hello")
    assert repo.prompt_budget_total_count() == 0
