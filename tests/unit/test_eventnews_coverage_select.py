"""WF-2-06: Large event_news safe coverage selection + preselected=True drift prevention."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from src.eventnews import generator as gen
from src.eventnews.coverage_select import (
    SelectionContext,
    select_members_coverage,
)
from src.eventnews.models import MemberArticle


def _member(
    idx: int,
    *,
    title: str | None = None,
    feed: str | None = None,
    feed_url: str | None = None,
    entities: frozenset[tuple[str, str]] = frozenset(),
    body: str = "Incident body text with details.",
) -> MemberArticle:
    return MemberArticle(
        article_id=f"art-{idx:02d}",
        title=title or f"Incident Report {idx}",
        url=f"https://outlet{idx}.example.invalid/post/{idx}",
        feed_title=feed or f"Outlet {idx}",
        feed_url=feed_url or f"https://outlet{idx}.example.invalid/rss",
        host=f"outlet{idx}.example.invalid",
        importance="high",
        category="breach",
        status="posted",
        anchor_ts=datetime(2026, 12, 20, tzinfo=UTC) + timedelta(hours=idx),
        summary=body,
        body=body,
        entities=entities,
    )


def test_coverage_select_excludes_digest_and_low_centroid_outliers() -> None:
    members = [
        _member(
            0,
            feed="CISA Advisories",
            feed_url="https://www.cisa.gov/cybersecurity-advisories/all.xml",
            entities=frozenset({("cve", "CVE-2026-1000")}),
        ),
        _member(
            1, title="Weekly Security Roundup #42", entities=frozenset({("cve", "CVE-2026-9999")})
        ),
        _member(2, title="Outlier Unrelated Story", entities=frozenset({("actor", "FakeActor")})),
    ] + [
        _member(
            i,
            entities=frozenset({("cve", f"CVE-2026-{1000 + i}")}),
        )
        for i in range(3, 12)
    ]
    # All real articles align on [1, 0], outlier art-02 is orthogonal [0, 1] (< 0.55 centroid cos)
    embeddings = {m.article_id: np.array([1.0, 0.0], dtype=np.float32) for m in members}
    embeddings["art-02"] = np.array([0.0, 1.0], dtype=np.float32)
    ctx = SelectionContext(
        embeddings=embeddings,
        original_titles={"art-01": "Weekly Security Digest"},
        prev_source_ids=frozenset({"art-05"}),
    )
    selected, omitted = select_members_coverage(members, context=ctx, cap=8)
    ids = {m.article_id for m in selected}
    assert len(selected) == 8
    assert omitted == 4
    assert "art-00" in ids  # official first report
    assert "art-11" in ids  # latest update
    assert "art-05" in ids  # prev_source_ids continuity
    assert "art-01" not in ids  # digest roundup excluded
    assert "art-02" not in ids  # centroid outlier (< 0.55) excluded


def test_coverage_select_fallback_when_no_official_source() -> None:
    members = [_member(i, feed=f"Blog {i}") for i in range(12)]
    selected, omitted = select_members_coverage(members, context=SelectionContext(), cap=8)
    assert len(selected) == 8
    assert omitted == 4
    assert selected[0].article_id == "art-00"  # earliest non-digest fallback


def test_select_members_backward_compat_and_preselected_build_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    members = [_member(i) for i in range(12)]
    monkeypatch.setenv("EVENTNEWS_COVERAGE_SELECT", "0")
    sel_off, om_off = gen.select_members(members)
    assert len(sel_off) == 8
    assert om_off == 4

    monkeypatch.setenv("EVENTNEWS_COVERAGE_SELECT", "1")
    sel_on, om_on = gen.select_members(members, context=SelectionContext())
    assert len(sel_on) == 8
    assert om_on == 4

    # preselected=True skips second select_members call and preserves omitted count
    called = {"count": 0}
    orig = gen.select_members

    def _spy(*a: object, **kw: object) -> tuple[list[MemberArticle], int]:
        called["count"] += 1
        return orig(*a, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(gen, "select_members", _spy)
    prompt = gen.build_prompt(sel_on, "CVE-2026-1000", preselected=True, omitted_count=om_on)
    assert called["count"] == 0
    assert "[1]" in prompt
