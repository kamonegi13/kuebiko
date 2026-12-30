"""WF-2-11: SINGLE_ARTICLE_PRIORITY_BODY tests for judgment_classify and severity_axes."""

from __future__ import annotations

import pytest

from src.cti.judgment_classifier import build_judgment_prompt
from src.cti.severity_axes import build_body_prompt


def _long_article_with_late_facts(filler_blocks: int) -> tuple[str, str]:
    title = "Acme Corp discloses CVE-2026-55555 ransomware breach"
    lead = (
        "Acme Corp confirmed unauthorized access to its core billing platform.\n\n"
        "Investigators linked the intrusion to CVE-2026-55555 in perimeter appliances."
    )
    filler = "\n\n".join(
        f"Unrelated background paragraph {i} about generic market trends. " * 25
        for i in range(filler_blocks)
    )
    late_fact = (
        "Acme Corp later reported that 250,000 customer records were exfiltrated "
        "via CVE-2026-55555 during the intrusion."
    )
    boilerplate = "Related Articles\nAnother story about completely unrelated tech."
    return title, f"{lead}\n\n{filler}\n\n{late_fact}\n\n{boilerplate}"


def test_judgment_priority_body_flag_off_vs_on_and_summary_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    title, body = _long_article_with_late_facts(10)  # > 8,000 chars
    assert len(body) > 8000

    monkeypatch.setenv("SINGLE_ARTICLE_PRIORITY_BODY", "0")
    p_off = build_judgment_prompt(
        title=title, category="breach", body=body, published="2026-12-30", candidates=[]
    )
    assert "250,000 customer records" not in p_off

    monkeypatch.setenv("SINGLE_ARTICLE_PRIORITY_BODY", "1")
    p_on = build_judgment_prompt(
        title=title, category="breach", body=body, published="2026-12-30", candidates=[]
    )
    assert "250,000 customer records" in p_on
    assert "Related Articles" not in p_on

    # summary_text fallback must NOT apply priority extraction
    p_sum = build_judgment_prompt(
        title=title,
        category="breach",
        body=body,
        published="2026-12-30",
        candidates=[],
        used_summary_fallback=True,
    )
    assert p_sum == p_off


def test_severity_axes_priority_body_switches_cut_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    title, body = _long_article_with_late_facts(16)  # > 12,000 chars
    assert len(body) > 12000

    monkeypatch.setenv("SINGLE_ARTICLE_PRIORITY_BODY", "0")
    p_off = build_body_prompt(title, body, "2026-12-30")
    assert "(本文はここで切れています)" in p_off
    assert "(本文は中略を含みます)" not in p_off
    assert "250,000 customer records" not in p_off

    monkeypatch.setenv("SINGLE_ARTICLE_PRIORITY_BODY", "1")
    p_on = build_body_prompt(title, body, "2026-12-30")
    assert "250,000 customer records" in p_on
    assert "[...中略...]" in p_on
    assert "(本文は中略を含みます)" in p_on
    assert "(本文はここで切れています)" not in p_on
