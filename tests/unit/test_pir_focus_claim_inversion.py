"""WF-0a-01: pir_focus_claim_judge の記事外側×文内側ループ反転の単体テスト。"""

from __future__ import annotations

from typing import Any

import pytest

from src.config_loader import AppConfig
from src.digest import pir_daily_focus as pdf
from src.pir.evaluator import PirMatch
from src.pir.models import Pir


def _match(aid: str) -> PirMatch:
    return PirMatch(
        article_id=aid,
        title=f"Title {aid}",
        url=f"https://example.invalid/{aid}",
        feed_title="feed",
        importance="high",
        posted_channel=None,
        created_at="2026-12-30T00:00:00+00:00",
        matched_via=("keywords",),
        summary=f"Summary {aid}",
    )


@pytest.mark.asyncio
async def test_score_claim_sentences_iterates_article_outer_without_skip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[int, str]] = []
    score_table = {
        (1, "第一文の主張"): 0.90,
        (2, "第一文の主張"): 0.95,
        (1, "第二文の主張"): 0.10,
        (2, "第二文の主張"): 0.15,
    }

    async def fake_score(
        sentence: str, idx: int, match: PirMatch, *, config: AppConfig
    ) -> float | None:
        calls.append((idx, sentence))
        return score_table[(idx, sentence)]

    monkeypatch.setattr(pdf, "_claim_article_score", fake_score)
    monkeypatch.setattr(pdf, "_claim_threshold", lambda: 0.5)

    passed, failed = await pdf._score_claim_sentences(
        "第一文の主張。第二文の主張。",
        [_match("a1"), _match("a2")],
        config=AppConfig(),
    )

    assert calls == [
        (1, "第一文の主張"),
        (1, "第二文の主張"),
        (2, "第一文の主張"),
        (2, "第二文の主張"),
    ]
    assert passed == ["第一文の主張"]
    assert failed == ["第二文の主張"]


@pytest.mark.asyncio
async def test_shadow_claim_gate_iterates_article_outer_and_logs_true_max(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[int, str]] = []
    logged: list[dict[str, Any]] = []
    score_table = {
        (1, "第一文の主張"): 0.60,
        (2, "第一文の主張"): 0.92,
        (1, "第二文の主張"): 0.20,
        (2, "第二文の主張"): 0.10,
    }

    async def fake_score(
        sentence: str, idx: int, match: PirMatch, *, config: AppConfig
    ) -> float | None:
        calls.append((idx, sentence))
        return score_table[(idx, sentence)]

    def fake_info(event: str, **kwargs: Any) -> None:
        if event == "daily_focus_claim_gate_shadow":
            logged.append(kwargs)

    monkeypatch.setattr(pdf, "_claim_article_score", fake_score)
    monkeypatch.setattr(pdf, "_claim_threshold", lambda: 0.5)
    monkeypatch.setattr(pdf._log, "info", fake_info)

    pir = Pir(id="sir-test", title="Test SIR", description="desc")
    await pdf._shadow_claim_gate(
        "第一文の主張。第二文の主張。",
        pir=pir,
        matches=[_match("a1"), _match("a2")],
        config=AppConfig(),
        deadline=None,
    )

    assert calls == [
        (1, "第一文の主張"),
        (1, "第二文の主張"),
        (2, "第一文の主張"),
        (2, "第二文の主張"),
    ]
    assert len(logged) == 1
    assert logged[0]["scores"] == [0.92, 0.2]
    assert logged[0]["failed_index"] == [1]


@pytest.mark.asyncio
async def test_score_sentences_max_fail_open_on_all_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_none(
        sentence: str, idx: int, match: PirMatch, *, config: AppConfig
    ) -> float | None:
        return None

    monkeypatch.setattr(pdf, "_claim_article_score", fake_none)
    monkeypatch.setattr(pdf, "_claim_threshold", lambda: 0.5)

    passed, failed = await pdf._score_claim_sentences(
        "判定不能な主張。", [_match("a1")], config=AppConfig()
    )
    assert passed == ["判定不能な主張"]
    assert failed == []
