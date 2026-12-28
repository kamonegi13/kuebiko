"""増分 ACH 含意関門 (IS-10 / LEDGER_IMPLICATION_GATE) の単体テスト。"""

from __future__ import annotations

from typing import Any

import pytest

from src.synthesis.grounded.incremental import (
    PriorJudgmentView,
    _WireIncHypothesis,
    _WireIncremental,
    incremental_ground_and_score,
)


class _StubLLM:
    def __init__(self, out: _WireIncremental) -> None:
        self.out = out
        self.prompts: list[str] = []
        self.schemas: list[type[Any]] = []

    async def generate_structured(
        self,
        prompt: str,
        schema: type[Any],
        **_kwargs: Any,
    ) -> Any:
        self.prompts.append(prompt)
        self.schemas.append(schema)
        return self.out


def _prior(excerpts: tuple[dict[str, str], ...] = ()) -> PriorJudgmentView:
    return PriorJudgmentView(
        claim="欧州の金融機関を標的とした活動が継続している。",
        claim_type="pattern",
        leading_hypothesis="state_espionage",
        confidence="medium",
        hypotheses=({"hypothesis": "state_espionage", "consistent": 2, "inconsistent": 0},),
        indicators=("追加の C2 観測",),
        key_excerpts=excerpts,
    )


def _wire(implication: str) -> _WireIncremental:
    return _WireIncremental(
        evidence=[],
        hypotheses=[_WireIncHypothesis(hypothesis="state_espionage", consistent=1, inconsistent=0)],
        leading_hypothesis="state_espionage",
        confidence="medium",
        claim="欧州の金融機関を標的とした活動が継続している。",
        claim_type="pattern",
        implication=implication,
        key_assumptions=["欧州拠点のみ対象"],
        missing_evidence=["初期侵入経路"],
        indicators=["追加の C2 観測"],
    )


@pytest.mark.asyncio
async def test_implication_dropped_without_japan_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEDGER_IMPLICATION_GATE", "1")
    llm = _StubLLM(_wire("日本の金融機関でも同様の侵入経路への警戒が必要。"))
    sources = [
        {
            "article_id": "a1",
            "title": "European bank targeted by intrusion",
            "text": "Attackers compromised a European bank via VPN appliance.",
            "feed_title": "BleepingComputer",
        }
    ]
    res = await incremental_ground_and_score(
        llm=llm,  # type: ignore[arg-type]
        situation_title="European bank campaign",
        prior=_prior(({"polarity": "supports", "excerpt": "European bank VPN exploit"},)),
        domain="cyber",
        sources=sources,
        tier_by_id={"a1": "news"},
    )
    assert res.analysis.implication == ""


@pytest.mark.asyncio
async def test_implication_kept_with_japan_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEDGER_IMPLICATION_GATE", "1")
    imp = "日本の金融機関でも同様の侵入経路への警戒が必要。"
    llm = _StubLLM(_wire(imp))
    sources = [
        {
            "article_id": "a1",
            "title": "Banks in Japan and Europe targeted",
            "text": "JPCERT issued an advisory regarding intrusions in Japan.",
            "feed_title": "BleepingComputer",
        }
    ]
    res = await incremental_ground_and_score(
        llm=llm,  # type: ignore[arg-type]
        situation_title="Global bank campaign",
        prior=_prior(),
        domain="cyber",
        sources=sources,
        tier_by_id={"a1": "news"},
    )
    assert res.analysis.implication == imp


@pytest.mark.asyncio
async def test_implication_gate_does_not_change_prompt_or_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sources = [
        {
            "article_id": "a1",
            "title": "European bank targeted",
            "text": "Attackers compromised a European bank.",
            "feed_title": "BleepingComputer",
        }
    ]
    monkeypatch.setenv("LEDGER_IMPLICATION_GATE", "0")
    llm_off = _StubLLM(_wire("日本の金融機関への影響は不明。"))
    await incremental_ground_and_score(
        llm=llm_off,  # type: ignore[arg-type]
        situation_title="European bank campaign",
        prior=_prior(),
        domain="cyber",
        sources=sources,
        tier_by_id={"a1": "news"},
    )

    monkeypatch.setenv("LEDGER_IMPLICATION_GATE", "1")
    llm_on = _StubLLM(_wire("日本の金融機関への影響は不明。"))
    await incremental_ground_and_score(
        llm=llm_on,  # type: ignore[arg-type]
        situation_title="European bank campaign",
        prior=_prior(),
        domain="cyber",
        sources=sources,
        tier_by_id={"a1": "news"},
    )
    assert llm_off.prompts == llm_on.prompts
    assert llm_off.schemas == llm_on.schemas


@pytest.mark.asyncio
async def test_implication_gate_off_is_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEDGER_IMPLICATION_GATE", "0")
    imp = "日本の金融機関でも同様の侵入経路への警戒が必要。"
    llm = _StubLLM(_wire(imp))
    sources = [
        {
            "article_id": "a1",
            "title": "European bank targeted",
            "text": "Attackers compromised a European bank.",
            "feed_title": "BleepingComputer",
        }
    ]
    res = await incremental_ground_and_score(
        llm=llm,  # type: ignore[arg-type]
        situation_title="European bank campaign",
        prior=_prior(),
        domain="cyber",
        sources=sources,
        tier_by_id={"a1": "news"},
    )
    assert res.analysis.implication == imp
