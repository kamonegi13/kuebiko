"""地政学の救済: 学習版の本番判定 (GEO-LEARNED 採用・常時 ON)。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

import src.pipeline.geo_rescue_v2 as gv2
from src.tools.article_model import Article
from src.tools.article_triage import TriageDecision


def _article() -> Article:
    return Article(
        id="a1",
        url="https://example.com/a1",
        title="Russia drills",
        summary_html="",
        published=datetime(2026, 11, 17, tzinfo=UTC),
        feed_title="Feed",
        feed_url="https://example.com/feed",
    )


def _outcome(rescued: bool) -> gv2.V2Outcome:
    return gv2.V2Outcome(
        flat_rescued=False,
        pir_rescued=False,
        rescued=rescued,
        reason_text="r",
        cue_kinds=("nation",),
    )


async def _run(
    monkeypatch: pytest.MonkeyPatch, *, v2: gv2.V2Outcome, learned: Any
) -> gv2.V2Outcome:
    async def fake_decide(*_a: Any, **_k: Any) -> gv2.V2Outcome:
        return v2

    calls: list[int] = []

    async def fake_learned(*_a: Any, **_k: Any) -> float | None:
        calls.append(1)
        if isinstance(learned, Exception):
            raise learned
        return float(learned) if learned is not None else None

    monkeypatch.setattr(gv2, "_decide", fake_decide)
    monkeypatch.setattr(gv2, "_learned_probability", fake_learned)
    out = await gv2.decide_v2(
        _article(),
        TriageDecision(importance="low", reason="r"),
        preview="text",
        prompt_mode="flat",
        rescue_llm=object(),  # type: ignore[arg-type]
        think=False,
        config=object(),  # type: ignore[arg-type]
        keep={"medium", "high"},
    )
    _run.calls = len(calls)  # type: ignore[attr-defined]
    return out


@pytest.mark.asyncio
async def test_mode1_learned_overrides_v2_rescue(monkeypatch: pytest.MonkeyPatch) -> None:
    """GEO-LEARNED 採用 (常時 ON): v2 が救っても学習版が救わなければ救わない。"""
    monkeypatch.setattr(gv2, "_learned_threshold", lambda: 0.4)
    out = await _run(monkeypatch, v2=_outcome(True), learned=0.1)
    assert out.rescued is False
    assert out.learned_p == 0.1


@pytest.mark.asyncio
async def test_mode1_learned_rescues_v2_no(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gv2, "_learned_threshold", lambda: 0.4)
    out = await _run(monkeypatch, v2=_outcome(False), learned=0.9)
    assert out.rescued is True


@pytest.mark.asyncio
async def test_mode1_failure_falls_back_to_v2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gv2, "_learned_threshold", lambda: 0.4)
    out = await _run(monkeypatch, v2=_outcome(True), learned=RuntimeError("x"))
    assert out.rescued is True
    assert out.fallback is None
