"""vnext 月形式と relative 保持 (常時 ON)。"""

from __future__ import annotations

from datetime import date

from src.pipeline.summary import _normalize_temporal, event_date_precision

_REF = date(2026, 6, 27)


def test_first_of_month_is_day() -> None:
    assert event_date_precision("2026-03-01", "2026-03-01", "occurred") == "day"
    assert event_date_precision("2026-03", "2026-03-01", "occurred") == "month"
    assert event_date_precision("2026-03-10", "2026-03-10", "occurred") == "day"


def test_relative_without_date_is_kept() -> None:
    ev, basis, _ = _normalize_temporal(None, "relative", None, reference=_REF)
    assert (ev, basis) == (None, "relative")
    assert event_date_precision(None, None, "relative") == "relative"
    # relative 以外の basis は日付があるときだけ
    assert _normalize_temporal(None, "occurred", None, reference=_REF)[1] is None
