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


def test_window_excerpt_flag_off_keeps_legacy_1800_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISCREPANCY_WINDOW_EXCERPT", "0")
    pad = "A" * 2000
    members = [
        _member("a1", "Outlet A", "Summary A", body=f"{pad} Tail notes CVE-2026-8888."),
        _member("a2", "Outlet B", "Summary B", body=f"{pad} Tail notes CVE-2026-9999."),
    ]
    prompt, shown = discrepancy_check.build_discrepancy_prompt_with_texts(members)
    assert len(shown[1]) == 1800
    assert "CVE-2026-8888" not in shown[1]
    assert prompt == discrepancy_check.build_discrepancy_prompt(members)


def test_window_excerpt_flag_on_preserves_head_and_adds_diff_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DISCREPANCY_WINDOW_EXCERPT", "1")
    head_a = "HeadA " + ("x" * 1794)
    head_b = "HeadB " + ("y" * 1794)
    tail_a = (" filler" * 200) + " Later report cites CVE-2026-8888 affecting 12000 servers."
    tail_b = (" filler" * 200) + " Later report cites CVE-2026-9999 affecting 45000 servers."
    members = [
        _member("a1", "Outlet A", "Summary A", body=head_a + tail_a),
        _member("a2", "Outlet B", "Summary B", body=head_b + tail_b),
    ]
    prompt, shown = discrepancy_check.build_discrepancy_prompt_with_texts(members)
    assert shown[1].startswith(head_a)
    assert shown[2].startswith(head_b)
    assert "CVE-2026-8888" in shown[1]
    assert "CVE-2026-9999" in shown[2]
    assert len(shown[1]) <= 3600
    assert len(shown[2]) <= 3600
    assert "CVE-2026-8888" in prompt
    assert "CVE-2026-9999" in prompt


@pytest.mark.asyncio
async def test_window_excerpt_filter_uses_shown_excerpt_and_accepts_tail_anchor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.eventnews.v8_rows import DiscrepancyV8

    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "1")
    monkeypatch.setenv("DISCREPANCY_WINDOW_EXCERPT", "1")
    pad = "Background details. " * 120  # > 2000 chars
    anchor_a = "Vendor A confirmed 12000 affected hosts in CVE-2026-8888."
    anchor_b = "Vendor B estimated 45000 affected hosts in CVE-2026-9999."
    members = [
        _member("a1", "Outlet A", "Summary A", body=pad + (" more text" * 300) + " " + anchor_a),
        _member("a2", "Outlet B", "Summary B", body=pad + (" more text" * 300) + " " + anchor_b),
    ]

    class _ReturningLLM:
        def __init__(self) -> None:
            self.calls = 0

        async def generate_structured(self, *_args: Any, **_kwargs: Any) -> Any:
            self.calls += 1
            return discrepancy_check.DiscrepancyCheckOutput(
                discrepancies=[
                    DiscrepancyV8(
                        text="被害規模について媒体間で食い違いがある。",
                        kind="conflict",
                        source_a=1,
                        anchor_a=anchor_a,
                        source_b=2,
                        anchor_b=anchor_b,
                        subject="",
                        paragraph=0,
                        section="discrepancies",
                    )
                ]
            )

    llm = _ReturningLLM()
    out = await discrepancy_check.check_discrepancies(members, llm, item_id="ev-win")  # type: ignore[arg-type]
    assert llm.calls == 1
    assert len(out) == 1


@pytest.mark.asyncio
async def test_window_excerpt_skips_llm_when_no_diff_candidate_fits_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "1")
    monkeypatch.setenv("DISCREPANCY_WINDOW_EXCERPT", "1")
    pad = "Same intro text. " * 120
    members = [
        _member("a1", "Outlet A", "Summary A", body=pad + " tail CVE-2026-7777"),
        _member("a2", "Outlet B", "Summary B", body=pad + " tail CVE-2026-8888"),
    ]
    # Simulate zero window capacity so tail-only diffs cannot fit into shown_excerpts
    monkeypatch.setattr(discrepancy_check, "_MAX_DIFF_WINDOWS", 0)
    llm = _SpyLLM()
    out = await discrepancy_check.check_discrepancies(members, llm, item_id="ev-skip")  # type: ignore[arg-type]
    assert out == []
    assert llm.calls == 0
