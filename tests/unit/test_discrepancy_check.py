"""Tests for IN-01 (discrepancy_check.should_check and skip_reason)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from src.eventnews import discrepancy_check
from src.eventnews.models import MemberArticle


def _member(aid: str, feed: str, summary: str, body: str = "") -> MemberArticle:
    return MemberArticle(
        article_id=aid,
        title=f"Title {aid}",
        url=f"https://example.invalid/{aid}",
        feed_title=feed,
        feed_url=f"https://example.invalid/{feed.lower().replace(' ', '')}/rss",
        host="example.invalid",
        importance="high",
        category="breach",
        status="posted",
        anchor_ts=datetime(2026, 12, 27, tzinfo=UTC),
        summary=summary,
        body=body or summary,
        entities=frozenset(),
    )


class _SpyLLM:
    def __init__(self) -> None:
        self.calls = 0

    async def generate_structured(self, *_args: Any, **_kwargs: Any) -> Any:
        self.calls += 1
        return discrepancy_check.DiscrepancyCheckOutput(discrepancies=[])


@pytest.mark.asyncio
async def test_step_not_called_when_rows_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "0")
    members = [
        _member("a1", "Outlet A", "Victim count is 100 users affected by CVE-2026-1111."),
        _member("a2", "Outlet B", "Victim count is 500 users affected by CVE-2026-2222."),
    ]
    assert discrepancy_check.should_check(members) is False
    assert discrepancy_check.skip_reason(members) == "rows_off"
    llm = _SpyLLM()
    out = await discrepancy_check.check_discrepancies(members, llm, item_id="ev-1")  # type: ignore[arg-type]
    assert out == []
    assert llm.calls == 0


@pytest.mark.asyncio
async def test_called_when_rows_on_and_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "1")
    members = [
        _member("a1", "Outlet A", "Victim count is 100 users affected by CVE-2026-1111."),
        _member("a2", "Outlet B", "Victim count is 500 users affected by CVE-2026-2222."),
    ]
    assert discrepancy_check.should_check(members) is True
    assert discrepancy_check.skip_reason(members) is None
    llm = _SpyLLM()
    out = await discrepancy_check.check_discrepancies(members, llm, item_id="ev-2")  # type: ignore[arg-type]
    assert out == []
    assert llm.calls == 1


@pytest.mark.asyncio
async def test_not_called_for_single_outlet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "1")
    members = [
        _member("a1", "Outlet A", "Victim count is 100 users affected by CVE-2026-1111."),
        _member("a2", "Outlet A", "Victim count is 500 users affected by CVE-2026-2222."),
    ]
    assert discrepancy_check.should_check(members) is False
    assert discrepancy_check.skip_reason(members) == "one_outlet"
    llm = _SpyLLM()
    out = await discrepancy_check.check_discrepancies(members, llm, item_id="ev-3")  # type: ignore[arg-type]
    assert out == []
    assert llm.calls == 0
