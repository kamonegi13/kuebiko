"""LM-06 手順1: slot_render が実際に送った render_v9.j2 の prompt を記録することを固定する。"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from src.storage.run_history import RunHistoryRepository
from src.synthesis.grounded.slot_render import WireJudgmentClauses, generate_clauses
from src.tools.model_tiers import Step
from src.tools.provenance_client import ProvenanceClient
from src.tools.task_prefix import TaskPrefixClient


@pytest.mark.asyncio
async def test_recorded_render_prompt_equals_prompt_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.unit.test_synthesis_cot_notes import _estimate

    monkeypatch.delenv("GENERATION_INPUT_RECORD", raising=False)
    recorded: list[dict[str, Any]] = []
    monkeypatch.setattr(
        RunHistoryRepository,
        "record_generation_input",
        lambda _self, **kw: recorded.append(kw),
    )

    sent_raw: list[str] = []

    class _FakeLLM:
        model = "kuebiko-sft:n21b_sft"

        async def generate_structured(
            self, prompt: str, schema: Any, **_kw: Any
        ) -> WireJudgmentClauses:
            assert schema is WireJudgmentClauses
            sent_raw.append(prompt)
            return WireJudgmentClauses(headline_clause="見出し。", items=[], watch_clause="注視。")

    client = TaskPrefixClient(
        ProvenanceClient(_FakeLLM(), Step.SYNTHESIS_NARRATIVE),  # type: ignore[arg-type]
        step=Step.SYNTHESIS_NARRATIVE,
    )
    est = _estimate()
    await generate_clauses(llm=client, est=est, period_label="2026-12-28")

    assert len(sent_raw) == 1
    assert len(recorded) == 1
    row = recorded[0]
    assert row["step"] == "synthesis_render"
    assert row["product_kind"] == "synthesis_grounded_render"
    assert row["product_id"] == f"{est.period_type}:2026-12-28:render"
    assert row["prompt_text"] == sent_raw[0]
    assert row["prompt_sha256"] == hashlib.sha256(sent_raw[0].encode("utf-8")).hexdigest()
    data = json.loads(row["input_json"])
    assert data["period_label"] == "2026-12-28"
    assert data["ranked_ids"]
