"""WF-2-09c: ADVERSARIAL_CHUNK_GUARD unit tests (salience + actor grouping)."""

from __future__ import annotations

from typing import Any

import pytest

from src.synthesis.grounded.adversary import (
    _WireReview,
    _WireReviews,
    adversarial_review,
    partition_adversarial_chunks,
)
from src.synthesis.grounded.estimate import HypothesisScore, KeyJudgment


def _judgment(idx: int, *, confidence: str = "medium") -> KeyJudgment:
    return KeyJudgment(
        id=f"s-{idx:02d}",
        domain="cyber_incident",
        claim=f"Claim {idx}",
        leading_hypothesis="direct_targeting",
        confidence=confidence,  # type: ignore[arg-type]
        confidence_basis="test",
        hypotheses=(
            HypothesisScore("direct_targeting", consistent=2, inconsistent=0, verdict="leading"),
        ),
        evidence=(),
    )


def test_partition_keeps_top20_salience_first_and_groups_remainder_by_actor() -> None:
    judgments = tuple(_judgment(i, confidence="high" if i >= 20 else "low") for i in range(25))
    entities = {
        "s-15": frozenset({"actor:APT28"}),
        "s-16": frozenset({"actor:Lazarus"}),
        "s-17": frozenset({"actor:APT28"}),
        "s-18": frozenset(),
        "s-19": frozenset({"actor:Lazarus"}),
    }
    chunks = partition_adversarial_chunks(judgments, entities_by_sid=entities, chunk_limit=20)
    assert len(chunks) == 2
    assert len(chunks[0]) == 20
    assert len(chunks[1]) == 5
    # All 5 high-confidence judgments (s-20..s-24) must be in chunk 0
    chunk0_ids = {j.id for j in chunks[0]}
    for i in range(20, 25):
        assert f"s-{i:02d}" in chunk0_ids
    # Remainder chunk groups APT28 adjacent and Lazarus adjacent
    rem_ids = [j.id for j in chunks[1]]
    assert rem_ids[:2] == ["s-15", "s-17"]
    assert rem_ids[2:4] == ["s-16", "s-19"]


@pytest.mark.asyncio
async def test_adversarial_review_chunks_only_when_flag_on_and_over_20(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    judgments = tuple(_judgment(i) for i in range(24))

    class _CountingLLM:
        def __init__(self) -> None:
            self.calls = 0

        async def generate_structured(self, prompt: str, *_a: Any, **_kw: Any) -> _WireReviews:
            self.calls += 1
            reviews = [
                _WireReview(judgment_id=j.id, refutes_leading=False, strongest_counter="ok")
                for j in judgments
                if j.id in prompt
            ]
            return _WireReviews(reviews=reviews)

    monkeypatch.setenv("ADVERSARIAL_CHUNK_GUARD", "0")
    llm_off = _CountingLLM()
    out_off = await adversarial_review(llm=llm_off, judgments=judgments)  # type: ignore[arg-type]
    assert llm_off.calls == 1
    assert len(out_off) == 24

    monkeypatch.setenv("ADVERSARIAL_CHUNK_GUARD", "1")
    llm_on = _CountingLLM()
    out_on = await adversarial_review(llm=llm_on, judgments=judgments)  # type: ignore[arg-type]
    assert llm_on.calls == 2
    assert len(out_on) == 24
