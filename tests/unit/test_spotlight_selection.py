"""WF-2-04: pir_spotlight event collapse + deterministic diversity selection + bounded L1."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from src.pir.evaluator import PirMatch
from src.pir.models import Pir, StrongSignals
from src.spotlight.selection import (
    SPOTLIGHT_L1_PER_ITEM_MAX,
    SPOTLIGHT_L1_TOTAL_BUDGET,
    SpotlightCandidate,
    build_candidates,
    collapse_by_event,
    format_bounded_l1_summaries,
    select_diverse_candidates,
    select_spotlight_matches,
)
from src.spotlight.staged import build_stage_prompt, prompt_candidates


def _match(
    aid: str,
    *,
    feed: str = "Security News",
    feed_url: str = "https://news.example.invalid/rss",
    imp: str = "medium",
    ts: str = "2026-12-28T00:00:00+00:00",
    summary: str = "Summary text.",
    channel: str | None = "watch",
) -> PirMatch:
    return PirMatch(
        article_id=aid,
        title=f"Title {aid}",
        url=f"https://example.invalid/{aid}",
        feed_title=feed,
        importance=imp,
        posted_channel=channel,
        created_at=ts,
        matched_via=("keywords",),
        feed_url=feed_url,
        summary=summary,
        reported_at=ts,
    )


def test_collapse_by_event_prefers_official_and_backfills_below_min() -> None:
    # 6 articles collapsed into only 2 events -> must backfill secondary articles to reach 5
    matches = [
        _match("e1-news", feed="Blog", ts="2026-12-28T10:00:00+00:00"),
        _match(
            "e1-off",
            feed="CISA Advisories",
            feed_url="https://www.cisa.gov/cybersecurity-advisories/all.xml",
            imp="high",
            ts="2026-12-28T09:00:00+00:00",
        ),
        _match("e1-sec2", feed="News2", imp="medium", ts="2026-12-28T08:00:00+00:00"),
        _match("e2-a", feed="NewsA", imp="high", ts="2026-12-28T12:00:00+00:00"),
        _match("e2-b", feed="NewsB", imp="medium", ts="2026-12-28T11:00:00+00:00"),
        _match("e2-c", feed="NewsC", imp="low", ts="2026-12-28T07:00:00+00:00"),
    ]
    ev_map = {
        "e1-news": "ev-1",
        "e1-off": "ev-1",
        "e1-sec2": "ev-1",
        "e2-a": "ev-2",
        "e2-b": "ev-2",
        "e2-c": "ev-2",
    }
    cands = build_candidates(
        matches,
        event_by_aid=ev_map,
        actors_by_aid={"e1-news": frozenset({"APT28"})},
        cves_by_aid={"e1-off": frozenset({"CVE-2026-1111"})},
        meta_by_aid={},
    )
    collapsed = collapse_by_event(cands, min_count=5)
    assert len(collapsed) == 5
    # Official CISA article wins as primary rep for ev-1 and inherits aggregated actor+CVE
    ev1_rep = next(c for c in collapsed if c.match.article_id == "e1-off")
    assert ev1_rep.event_size == 3
    assert "APT28" in ev1_rep.actors
    assert "CVE-2026-1111" in ev1_rep.cves


def test_select_diverse_candidates_fills_5_required_slots_and_caps_at_18() -> None:
    cands: list[SpotlightCandidate] = []
    for i in range(30):
        m = _match(
            f"a-{i:02d}",
            feed="CISA" if i == 0 else "DailyNews",
            feed_url="https://www.cisa.gov/rss" if i == 0 else "https://news.example.invalid/rss",
            imp="high" if i < 3 else "medium",
            ts=f"2026-12-{(i % 28) + 1:02d}T00:00:00+00:00",
        )
        cands.append(
            SpotlightCandidate(
                match=m,
                event_item_id=f"ev-{i}",
                actors=frozenset({f"Actor{i}"}) if i % 5 == 0 else frozenset(),
                cves=frozenset({f"CVE-2026-{1000 + i}"}) if i == 12 else frozenset(),
                victim_sector=f"sector_{i % 6}",
                victim_country="JP" if i == 19 else "US",
                i_infra=(i == 19),
                reliability="official" if i == 0 else "news",
            )
        )
    selected = select_diverse_candidates(cands, max_candidates=18)
    assert len(selected) == 18
    ids = {c.match.article_id for c in selected}
    assert "a-00" in ids  # official high
    assert "a-19" in ids  # JP + critical infra required slot
    assert "a-12" in ids  # CVE required slot


def test_bounded_l1_summaries_and_staged_template_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    long_summary = ("攻撃者は既知の脆弱性を悪用して認証情報を窃取した。" * 30).strip()
    matches = [_match(f"a-{i}", summary=long_summary) for i in range(18)]
    bounded = format_bounded_l1_summaries(matches)
    assert sum(len(v) for v in bounded.values()) <= SPOTLIGHT_L1_TOTAL_BUDGET
    assert all(len(v) <= SPOTLIGHT_L1_PER_ITEM_MAX for v in bounded.values())
    assert all(len(v) > 300 for v in bounded.values())

    pir = Pir(
        id="pir_test",
        title="Test PIR",
        description="Monitor test threats.",
        strong_signals=StrongSignals(),
    )
    cand_dicts = [
        {
            "article_id": "a-0",
            "title": "Long Summary Case",
            "url": "https://example.invalid/a-0",
            "feed_title": "CISA",
            "importance": "high",
            "reliability": "official",
            "created_at_jst": "2026-12-30 09:00 JST",
            "summary": bounded["a-0"],
            "ttps": [],
        }
    ]
    monkeypatch.setenv("SPOTLIGHT_EVENT_DIVERSE_L1", "0")
    p_off = build_stage_prompt(
        "events", pir=pir, period_label="2026-12", candidate_articles=cand_dicts
    )
    parsed_off = prompt_candidates(p_off)
    assert len(parsed_off[0]["summary"]) == 300

    monkeypatch.setenv("SPOTLIGHT_EVENT_DIVERSE_L1", "1")
    p_on = build_stage_prompt(
        "events", pir=pir, period_label="2026-12", candidate_articles=cand_dicts
    )
    parsed_on = prompt_candidates(p_on)
    assert len(parsed_on[0]["summary"]) == len(bounded["a-0"])
    assert len(parsed_on[0]["summary"]) > 300


def test_select_spotlight_matches_fail_open_on_repo_errors() -> None:
    @dataclass
    class _BrokenRepo:
        def event_item_ids_by_article(self, _ids: Any) -> dict[str, set[str]]:
            raise RuntimeError("db down")

        def entities_for_articles(self, _ids: Any, entity_type: str = "") -> dict[str, list[str]]:
            _ = entity_type
            raise RuntimeError("db down")

        def _connect(self) -> Any:
            raise RuntimeError("db down")

    matches = [_match(f"a-{i}", summary="S" * 500) for i in range(8)]
    selected, summaries = select_spotlight_matches(matches, repo=_BrokenRepo(), max_candidates=6)
    assert len(selected) == 6
    assert len(summaries) == 6
