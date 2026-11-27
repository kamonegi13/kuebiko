"""地政学の救済の判定の使い回し (2026-11-28、11-19 監査 D4 O1 の救済部分)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

import src.pipeline.geo_rescue_reuse as gr
from src.pipeline.filters import _rescue_geopolitical
from src.pipeline.geo_rescue_reuse import (
    GeoRescueDecisionCache,
    RescueKeyParts,
    rescue_key,
    reuse_mode,
)
from src.storage.run_history import RunHistoryRepository
from src.tools.article_model import Article
from src.tools.article_triage import TriageDecision

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "t.db")


def _parts(**kw: str) -> RescueKeyParts:
    base = {
        "url": "https://e/a",
        "model": "m",
        "flat_prompt": "p",
        "pir_prompt": "q",
        "prompt_mode": "flat",
        "v2_mode": "1",
        "learned_mode": "1",
        "learned_sha": "s1",
        "judge_model": "j",
        "preview": "pv",
    }
    base.update(kw)
    return RescueKeyParts(**base)


@pytest.mark.parametrize(
    "field,value",
    [
        ("url", "https://e/b"),
        ("model", "m2"),
        ("flat_prompt", "p2"),
        ("pir_prompt", "q2"),
        ("prompt_mode", "pir"),
        ("v2_mode", "shadow"),
        ("learned_mode", "union"),
        ("learned_sha", "s2"),
        ("judge_model", "j2"),
        ("preview", "pv2"),
    ],
)
def test_key_changes_with_every_decision_input(field: str, value: str) -> None:
    assert rescue_key(_parts()) != rescue_key(_parts(**{field: value}))


def test_key_is_stable() -> None:
    assert rescue_key(_parts()) == rescue_key(_parts())


def test_ttl_and_roundtrip(repo: RunHistoryRepository) -> None:
    GeoRescueDecisionCache(repo, now=NOW).put("k", rescued=True, reason="r")

    hit = GeoRescueDecisionCache(repo, now=NOW + timedelta(hours=23)).get("k")
    assert hit is not None and hit.rescued is True and hit.reason == "r"
    assert GeoRescueDecisionCache(repo, now=NOW + timedelta(hours=25)).get("k") is None


def test_mode_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(gr.FLAG, raising=False)
    assert reuse_mode() == "off"
    monkeypatch.setenv(gr.FLAG, "shadow")
    assert reuse_mode() == "shadow"
    monkeypatch.setenv(gr.FLAG, "1")
    assert reuse_mode() == "on"


def test_learned_sha_changes_with_file(tmp_path: Path) -> None:
    p = tmp_path / "m.json"
    p.write_text("a")
    first = gr.learned_model_sha(p)
    p.write_text("b")
    assert gr.learned_model_sha(p) != first
    assert gr.learned_model_sha(tmp_path / "none.json") == "none"


def _article() -> Article:
    return Article(
        id="a1",
        title="Navy exercise near the strait",
        url="https://example.com/a1",
        summary_html="<p>Military drills.</p>",
        published=NOW,
        feed_title="Feed",
        feed_url="https://example.com/feed",
    )


def _decisions() -> list[tuple[Article, str, bool, str]]:
    return [(_article(), "low", False, "地政学のため low")]


async def _rescue_twice(
    monkeypatch: pytest.MonkeyPatch, repo: RunHistoryRepository, result: TriageDecision
) -> AsyncMock:
    monkeypatch.setattr(gr, "RunHistoryRepository", lambda: repo)
    monkeypatch.setenv("GEO_RESCUE_V2", "0")
    monkeypatch.setenv("GEO_RESCUE_PROMPT", "flat")
    llm = AsyncMock()
    llm.model = "rescue-m"
    llm.generate_structured = AsyncMock(return_value=result)
    outs = []
    for _ in range(2):
        outs.append(
            await _rescue_geopolitical(
                _decisions(), llm, keep_importance={"high", "medium"}, think=False
            )
        )
    assert outs[0][1] == outs[1][1]
    return llm


@pytest.mark.asyncio
async def test_on_skips_llm_for_carried_over_rescue(
    monkeypatch: pytest.MonkeyPatch, repo: RunHistoryRepository
) -> None:
    monkeypatch.setenv(gr.FLAG, "1")

    llm = await _rescue_twice(monkeypatch, repo, TriageDecision(importance="medium", reason="x"))

    assert llm.generate_structured.await_count == 1


@pytest.mark.asyncio
async def test_failures_are_not_reused(
    monkeypatch: pytest.MonkeyPatch, repo: RunHistoryRepository
) -> None:
    monkeypatch.setenv(gr.FLAG, "1")

    llm = await _rescue_twice(
        monkeypatch, repo, TriageDecision(importance="medium", reason="e", error=True)
    )

    assert llm.generate_structured.await_count == 2


@pytest.mark.asyncio
async def test_shadow_calls_llm_every_time(
    monkeypatch: pytest.MonkeyPatch, repo: RunHistoryRepository
) -> None:
    monkeypatch.setenv(gr.FLAG, "shadow")

    llm = await _rescue_twice(monkeypatch, repo, TriageDecision(importance="medium", reason="x"))

    assert llm.generate_structured.await_count == 2


@pytest.mark.asyncio
async def test_off_never_touches_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(gr.FLAG, raising=False)
    monkeypatch.setenv("GEO_RESCUE_V2", "0")

    def _fail() -> RunHistoryRepository:
        raise AssertionError("DB に触れた")

    monkeypatch.setattr(gr, "RunHistoryRepository", _fail)
    llm = AsyncMock()
    llm.model = "m"
    llm.generate_structured = AsyncMock(return_value=TriageDecision(importance="low", reason="x"))

    await _rescue_geopolitical(_decisions(), llm, keep_importance={"high", "medium"}, think=False)
