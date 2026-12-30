"""WF-0a-03: 3 ステップの明示的 max_tokens と ProvenanceClient 経由の切断フォールバック検証。"""

from __future__ import annotations

from typing import Any, TypeVar

import pytest
from pydantic import BaseModel

from src.cti import judgment_classifier
from src.eventnews import event_kind
from src.pipeline import dedup_judge
from src.tools.llm_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    MAX_STRUCTURED_ATTEMPTS,
    LLMClient,
    LLMResponse,
)
from src.tools.llm_truncation import note_hit_cap, note_observed, note_salvaged
from src.tools.model_tiers import Step
from src.tools.provenance_client import ProvenanceClient

_T = TypeVar("_T", bound=BaseModel)


class _RecordingClient(LLMClient):
    """max_tokens を記録し、オプションで salvaged (切断救済) 応答を返す fake client。"""

    def __init__(self, payload: dict[str, Any], *, simulate_salvage: bool = False) -> None:
        self._payload = payload
        self._simulate_salvage = simulate_salvage
        self.seen_max_tokens: list[int] = []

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
        self.seen_max_tokens.append(max_tokens)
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
        self.seen_max_tokens.append(max_tokens)
        note_observed()
        if self._simulate_salvage:
            note_hit_cap()
            note_salvaged()
        return schema.model_validate(self._payload)


@pytest.mark.asyncio
async def test_event_kind_passes_max_tokens_64_and_warns_on_invalid_or_truncated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(event_kind._log, "warning", lambda ev, **kw: warnings.append(ev))

    ok_inner = _RecordingClient({"kind": "breach"})
    res = await event_kind.classify(ProvenanceClient(ok_inner, Step.EVENT_KIND), "T", "S")
    assert res == "breach"
    assert ok_inner.seen_max_tokens == [64]

    bad_inner = _RecordingClient({"kind": "not_a_kind"})
    res_bad = await event_kind.classify(ProvenanceClient(bad_inner, Step.EVENT_KIND), "T", "S")
    assert res_bad == event_kind.FALLBACK_KIND
    assert "event_kind_invalid_value" in warnings

    trunc_inner = _RecordingClient({"kind": "breach"}, simulate_salvage=True)
    res_trunc = await event_kind.classify(ProvenanceClient(trunc_inner, Step.EVENT_KIND), "T", "S")
    assert res_trunc == event_kind.FALLBACK_KIND
    assert "event_kind_classify_failed" in warnings


@pytest.mark.asyncio
async def test_dedup_judge_passes_max_tokens_256_and_falls_back_on_truncated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(dedup_judge._log, "warning", lambda ev, **kw: warnings.append(ev))

    ok_inner = _RecordingClient({"verdict": "duplicate", "reason": "same"})
    res = await dedup_judge.is_duplicate(
        ProvenanceClient(ok_inner, Step.DEDUP_CLUSTER_JUDGE),
        skipped_title="A",
        skipped_feed="F",
        matched_title="B",
    )
    assert res is True
    assert ok_inner.seen_max_tokens == [256]

    trunc_inner = _RecordingClient({"verdict": "duplicate", "reason": "cut"}, simulate_salvage=True)
    res_trunc = await dedup_judge.is_duplicate(
        ProvenanceClient(trunc_inner, Step.DEDUP_CLUSTER_JUDGE),
        skipped_title="A",
        skipped_feed="F",
        matched_title="B",
    )
    assert res_trunc is None
    assert "dedup_cluster_judge_failed" in warnings


@pytest.mark.asyncio
async def test_judgment_classifier_passes_max_tokens_1024_and_rejects_salvaged_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """JudgmentOut (全欄既定値) でも ProvenanceClient 経由で切断救済が拒否され None になる。"""
    warnings: list[str] = []
    monkeypatch.setattr(judgment_classifier._log, "warning", lambda ev, **kw: warnings.append(ev))

    ok_inner = _RecordingClient({"editorial_stance": "reported", "article_type": "breaking"})
    out = await judgment_classifier.classify_judgment(
        ProvenanceClient(ok_inner, Step.JUDGMENT_CLASSIFY),
        title="Incident",
        category="breach",
        body="A" * 300,
        published="2026-12-30",
        candidates=[],
    )
    assert out is not None
    assert ok_inner.seen_max_tokens == [1024]

    trunc_inner = _RecordingClient({}, simulate_salvage=True)
    out_trunc = await judgment_classifier.classify_judgment(
        ProvenanceClient(trunc_inner, Step.JUDGMENT_CLASSIFY),
        title="Incident",
        category="breach",
        body="A" * 300,
        published="2026-12-30",
        candidates=[],
    )
    assert out_trunc is None
    assert "judgment_classify_failed" in warnings
