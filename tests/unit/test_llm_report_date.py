"""LLM に渡す報道日 (T5) と recap の発生日の関門 (T6)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from src.cti.recap_event_date import apply_recap_event_date_gate, drop_compromise_with_event
from src.cti.severity_c import build_question
from src.storage.event_time import llm_report_date, report_date_jst


def test_report_date_jst_converts_aware_utc_to_next_day() -> None:
    assert report_date_jst(datetime(2026, 11, 15, 20, 0, tzinfo=UTC)) == "2026-11-16"


def test_report_date_jst_treats_naive_as_utc() -> None:
    assert report_date_jst(datetime(2026, 11, 15, 14, 59)) == "2026-11-15"
    assert report_date_jst(datetime(2026, 11, 15, 15, 0)) == "2026-11-16"


def test_report_date_jst_accepts_iso_strings_and_other_zones() -> None:
    assert report_date_jst("2026-11-15T20:00:00Z") == "2026-11-16"
    assert report_date_jst("2026-11-15 20:00:00+00:00") == "2026-11-16"
    est = timezone(timedelta(hours=-5))
    assert report_date_jst(datetime(2026, 11, 15, 12, 0, tzinfo=est)) == "2026-11-16"


@pytest.mark.parametrize("bad", [None, "", "  ", "not-a-date"])
def test_report_date_jst_returns_none_for_missing_or_garbage(bad: str | None) -> None:
    assert report_date_jst(bad) is None


def test_llm_report_date_default_utc_is_byte_identical_to_strftime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_REPORT_DATE_TZ", raising=False)
    ts = datetime(2026, 11, 15, 20, 0, tzinfo=UTC)
    assert llm_report_date(ts) == ts.strftime("%Y-%m-%d") == "2026-11-15"
    assert llm_report_date("2026-11-15 20:00:00+00:00") == "2026-11-15"
    assert llm_report_date(None) is None
    prompt = build_question("t", llm_report_date(ts), "b", "q")
    assert "公開日: 2026-11-15\n" in prompt


def test_llm_report_date_jst_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_REPORT_DATE_TZ", "jst")
    assert llm_report_date(datetime(2026, 11, 15, 20, 0, tzinfo=UTC)) == "2026-11-16"


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (None, ("2026-11-01", "stated")),
        ("0", ("2026-11-01", "stated")),
        ("shadow", ("2026-11-01", "stated")),
        ("1", (None, None)),
    ],
)
def test_recap_gate_modes(
    monkeypatch: pytest.MonkeyPatch, mode: str | None, expected: tuple[str | None, str | None]
) -> None:
    if mode is None:
        monkeypatch.delenv("RECAP_EVENT_DATE_NULL", raising=False)
    else:
        monkeypatch.setenv("RECAP_EVENT_DATE_NULL", mode)
    assert apply_recap_event_date_gate("recap", "2026-11-01", "stated", article_id="a") == expected


def test_recap_gate_ignores_other_types(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RECAP_EVENT_DATE_NULL", "1")
    assert apply_recap_event_date_gate("breaking", "2026-11-01", "stated") == (
        "2026-11-01",
        "stated",
    )


def test_recap_gate_also_drops_compromise_date(monkeypatch: pytest.MonkeyPatch) -> None:
    # 発生日を null にしたら侵害開始日も残さない (発生日より前の日付だけ採る既存の規則と同じ向き)
    monkeypatch.setenv("RECAP_EVENT_DATE_NULL", "1")
    assert drop_compromise_with_event("recap", "2026-10-01") is None
    monkeypatch.setenv("RECAP_EVENT_DATE_NULL", "shadow")
    assert drop_compromise_with_event("recap", "2026-10-01") == "2026-10-01"
    monkeypatch.setenv("RECAP_EVENT_DATE_NULL", "1")
    assert drop_compromise_with_event("breaking", "2026-10-01") == "2026-10-01"
