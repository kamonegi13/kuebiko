"""発表の出所の規則を唯一の出どころにする (docs/article_time_contract.md T8)。"""

from __future__ import annotations

import pytest

from src.cti.publication_event import apply_source_rule_event_date, source_rule_mode

ENV = "EVENT_DATE_SOURCE_RULE_ONLY"
LEAK = {"feed_title": "ransomware.live", "feed_url": "https://ransomware.live/"}
NEWS = {
    "feed_title": "Some News",
    "feed_url": "https://news.example/feed",
    "article_type": "breaking",
}


def test_default_mode_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV, raising=False)
    assert source_rule_mode() == "1"
    monkeypatch.setenv(ENV, "0")
    assert source_rule_mode() == "0"
    assert apply_source_rule_event_date(None, None, report_date="2026-11-28", **LEAK) == (
        None,
        None,
        False,
    )


def test_on_fills_report_date_and_disclosed_for_leak_site(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV, "1")
    out = apply_source_rule_event_date(None, None, report_date="2026-11-28", **LEAK)
    assert out == ("2026-11-28", "disclosed", True)


def test_on_overrides_relative_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV, "1")
    out = apply_source_rule_event_date(None, "relative", report_date="2026-11-28", **LEAK)
    assert out == ("2026-11-28", "disclosed", True)


def test_shadow_does_not_change(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV, "shadow")
    out = apply_source_rule_event_date(None, None, report_date="2026-11-28", **LEAK)
    assert out == (None, None, False)


def test_explicit_llm_date_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV, "1")
    out = apply_source_rule_event_date("2026-11-20", "occurred", report_date="2026-11-28", **LEAK)
    assert out == ("2026-11-20", "occurred", False)


def test_non_publication_source_is_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV, "1")
    assert apply_source_rule_event_date(None, None, report_date="2026-11-28", **NEWS) == (
        None,
        None,
        False,
    )


def test_recap_is_excluded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV, "1")
    out = apply_source_rule_event_date(
        None,
        None,
        report_date="2026-11-28",
        article_type="recap",
        **LEAK,
    )
    assert out == (None, None, False)


def test_missing_report_date_is_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV, "1")
    assert apply_source_rule_event_date(None, None, report_date=None, **LEAK) == (
        None,
        None,
        False,
    )
