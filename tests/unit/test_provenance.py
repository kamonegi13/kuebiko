"""M8 / LM-13: 呼び出しの来歴 (provenance.py / ProvenanceClient) のテスト。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TypeVar

import pytest
from pydantic import BaseModel

from src.storage import config_store
from src.storage.db_backend import connect as _real_connect
from src.tools.llm_client import LLMClient, LLMResponse
from src.tools.model_tiers import Step
from src.tools.provenance import (
    CallProvenance,
    capture_sent,
    compute_prompt_sha,
    current_call,
    invalidate_rubric_version_cache,
    last_response_stats,
    prompt_scope,
    record_response_stats,
    watch_response_stats,
)
from src.tools.provenance_client import ProvenanceClient
from src.tools.task_prefix import TaskPrefixClient, with_task_prefix

_T = TypeVar("_T", bound=BaseModel)


class _DummyOut(BaseModel):
    value: str


class _RecordingLLM(LLMClient):
    def __init__(self, model_name: str = "kuebiko-sft:s27det28c") -> None:
        self._model = model_name
        self.seen_calls: list[CallProvenance | None] = []
        self.prompts: list[tuple[str, str | None]] = []

    @property
    def model(self) -> str:
        return self._model

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 100,
        think: bool | None = None,
    ) -> LLMResponse:
        self.seen_calls.append(current_call())
        self.prompts.append((prompt, system))
        record_response_stats("hello world  ")
        return LLMResponse(text="ok", model=self._model)

    async def generate_structured(
        self,
        prompt: str,
        schema: type[_T],
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 100,
        think: bool | None = None,
        max_attempts: int = 1,
    ) -> _T:
        self.seen_calls.append(current_call())
        self.prompts.append((prompt, system))
        return schema.model_validate({"value": "ok"})


@pytest.mark.asyncio
async def test_sha_includes_task_marker() -> None:
    """TaskPrefixClient の内側に ProvenanceClient があり、sha は印付与後の値になる。"""
    inner = _RecordingLLM("kuebiko-sft:s27det28c")
    prov_client = ProvenanceClient(inner, Step.ARTICLE_SUMMARY)
    wrapped = TaskPrefixClient(prov_client, Step.ARTICLE_SUMMARY)

    raw_prompt = "記事を要約してください"
    expected_sent = with_task_prefix(raw_prompt, Step.ARTICLE_SUMMARY, inner.model)
    assert expected_sent != raw_prompt  # 印が付く前提

    with prompt_scope("briefing/summarizer.j2"), capture_sent() as sent:
        await wrapped.generate(raw_prompt)

    assert len(sent) == 1
    assert sent[0].prompt == expected_sent
    assert sent[0].provenance.prompt_sha == compute_prompt_sha(expected_sent)
    assert sent[0].provenance.prompt_sha != compute_prompt_sha(raw_prompt)
    assert sent[0].provenance.prompt_ref == "briefing/summarizer.j2"
    assert sent[0].provenance.step == Step.ARTICLE_SUMMARY.value
    assert inner.seen_calls == [sent[0].provenance]
    assert current_call() is None


@pytest.mark.asyncio
async def test_capture_sent_collects_calls_across_gather() -> None:
    """asyncio.gather / wait_for 越しの並列呼び出しでも同じ capture_sent list に集まる。"""
    inner = _RecordingLLM("gemma4:26b")
    client = ProvenanceClient(inner, Step.TRIAGE)

    async def _one(i: int) -> None:
        await asyncio.wait_for(client.generate(f"p-{i}", system=f"sys-{i}"), timeout=5.0)

    with prompt_scope("inline:article_triage"), capture_sent() as sent:
        await asyncio.gather(_one(1), _one(2), _one(3))

    assert len(sent) == 3
    assert {s.prompt for s in sent} == {"p-1", "p-2", "p-3"}
    assert all(s.provenance.prompt_ref == "inline:article_triage" for s in sent)
    for s in sent:
        assert s.provenance.prompt_sha == compute_prompt_sha(s.prompt, s.system)


@pytest.mark.asyncio
async def test_prompt_scope_resolves_rubric_version_and_response_stats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "prov.db"
    monkeypatch.setattr(config_store, "_backend_connect", lambda _p=None: _real_connect(db))
    invalidate_rubric_version_cache()
    v1 = config_store.save_config("summarizer_rubric", {"v": 1}, note="v1", db_path=db)

    inner = _RecordingLLM("gemma4:26b")
    client = ProvenanceClient(inner, Step.ARTICLE_SUMMARY)
    with (
        prompt_scope("briefing/summarizer.j2", "summarizer_rubric"),
        capture_sent() as sent,
        watch_response_stats(),
    ):
        await asyncio.wait_for(client.generate("body"), timeout=5.0)
        stats = last_response_stats()

    assert sent[0].provenance.prompt_ref == f"briefing/summarizer.j2|summarizer_rubric:v{v1}"
    assert stats is not None
    assert stats.raw_chars == len("hello world  ")
    assert stats.whitespace_chars == 3
    assert current_call() is None


@pytest.mark.asyncio
async def test_usage_record_carries_sha_and_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ollama (ローカル) と外部 (_usage_recorder) の両方で prompt_sha / prompt_ref が保存される。"""
    from src.storage.run_history import RunHistoryRepository
    from src.tools.llm_client import OllamaClient
    from src.tools.local_usage import LocalUsageRecord
    from src.tools.model_tiers import _usage_recorder

    db = tmp_path / "usage.db"
    repo = RunHistoryRepository(db_path=db)

    # 1. ローカル OllamaClient._emit_usage → record_local_llm_usage_batch
    emitted: list[LocalUsageRecord] = []
    client = OllamaClient(
        model="gemma4:26b",
        base_url="http://127.0.0.1:9",
        step=Step.ARTICLE_SUMMARY.value,
        usage_recorder=emitted.append,
    )

    class _FakeOllama(LLMClient):
        model = "gemma4:26b"

        async def generate(
            self,
            prompt: str,
            system: str | None = None,
            temperature: float = 0.0,
            max_tokens: int = 100,
            think: bool | None = None,
        ) -> LLMResponse:
            client._emit_usage(
                LocalUsageRecord(
                    step=Step.ARTICLE_SUMMARY.value,
                    model=self.model,
                    duration_ms=10,
                    input_tokens=5,
                    output_tokens=3,
                    max_tokens=max_tokens,
                    hit_token_cap=False,
                    structured=False,
                    output_chars=2,
                )
            )
            return LLMResponse(text="ok", model=self.model)

        async def generate_structured(
            self,
            prompt: str,
            schema: type[_T],
            system: str | None = None,
            temperature: float = 0.0,
            max_tokens: int = 100,
            think: bool | None = None,
            max_attempts: int = 1,
        ) -> _T:
            raise NotImplementedError

    wrapped_local = ProvenanceClient(_FakeOllama(), Step.ARTICLE_SUMMARY)
    with prompt_scope("briefing/summarizer.j2"):
        await wrapped_local.generate("hello local")

    assert len(emitted) == 1
    assert emitted[0].prompt_sha == compute_prompt_sha("hello local")
    assert emitted[0].prompt_ref == "briefing/summarizer.j2"
    repo.record_local_llm_usage_batch(emitted)

    # 2. 外部 _usage_recorder → record_llm_usage
    monkeypatch.setattr(
        "src.storage.run_history.RunHistoryRepository",
        lambda *_a, **_kw: repo,
    )
    ext_rec = _usage_recorder("anthropic", "claude-sonnet-4-6")

    class _FakeExternal(LLMClient):
        model = "claude-sonnet-4-6"

        async def generate(
            self,
            prompt: str,
            system: str | None = None,
            temperature: float = 0.0,
            max_tokens: int = 100,
            think: bool | None = None,
        ) -> LLMResponse:
            ext_rec(10, 20, 30)
            return LLMResponse(text="ok", model=self.model)

        async def generate_structured(
            self,
            prompt: str,
            schema: type[_T],
            system: str | None = None,
            temperature: float = 0.0,
            max_tokens: int = 100,
            think: bool | None = None,
            max_attempts: int = 1,
        ) -> _T:
            raise NotImplementedError

    wrapped_ext = ProvenanceClient(_FakeExternal(), Step.TRIAGE)
    with prompt_scope("inline:assistant"):
        await wrapped_ext.generate("hello ext", system="sys ext")

    with repo._connect() as conn:
        rows = conn.execute(
            "SELECT provider, step, prompt_sha, prompt_ref FROM llm_usage ORDER BY id ASC"
        ).fetchall()
    assert len(rows) == 2
    assert tuple(rows[0]) == (
        "ollama",
        Step.ARTICLE_SUMMARY.value,
        compute_prompt_sha("hello local"),
        "briefing/summarizer.j2",
    )
    assert tuple(rows[1]) == (
        "anthropic",
        Step.TRIAGE.value,
        compute_prompt_sha("hello ext", "sys ext"),
        "inline:assistant",
    )


class _SalvagingLLM(_RecordingLLM):
    async def generate_structured(
        self,
        prompt: str,
        schema: type[_T],
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 100,
        think: bool | None = None,
        max_attempts: int = 1,
    ) -> _T:
        from src.tools.llm_truncation import note_salvaged

        note_salvaged()
        return await super().generate_structured(
            prompt=prompt,
            schema=schema,
            system=system,
            temperature=temperature,
            max_tokens=max_tokens,
            think=think,
            max_attempts=max_attempts,
        )


@pytest.mark.asyncio
async def test_salvaged_output_rejected_for_strict_step() -> None:
    """IS-06: salvage=False の step では救済された構造化出力を例外にする。"""
    from src.tools.llm_client import LLMStructuredOutputError
    from src.tools.llm_truncation import watch_truncation

    client = ProvenanceClient(_SalvagingLLM(), Step.TRIAGE)
    with (
        watch_truncation() as outer_probe,
        pytest.raises(LLMStructuredOutputError, match="truncated"),
    ):
        await client.generate_structured("triage", _DummyOut)
    assert outer_probe.salvaged is True


@pytest.mark.asyncio
async def test_salvaged_output_kept_for_allowed_step() -> None:
    """IS-06: salvage=True の step では救済された構造化出力を通し、外側の probe にも印が届く。"""
    from src.tools.llm_truncation import watch_truncation

    for allowed_step in (
        Step.ARTICLE_SUMMARY,
        Step.SYNTHESIS_NARRATIVE,
        Step.SYNTHESIS_ANALYSIS,
        Step.PIR_SPOTLIGHT,
        Step.EVENT_NEWS,
    ):
        client = ProvenanceClient(_SalvagingLLM(), allowed_step)
        with watch_truncation() as outer_probe:
            out = await client.generate_structured("prompt", _DummyOut)
        assert out.value == "ok"
        assert outer_probe.salvaged is True
