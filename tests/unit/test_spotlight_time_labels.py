"""Spotlight の日付ラベルは日本時間・報道時刻の錨 (約束 §3 / §4)。"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from src.pir.evaluator import PirMatch, _to_pir_match
from src.spotlight import generator


def test_previous_period_label_is_japan_date(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange — UTC 15:00 = 日本の翌日 00:00 (期の先頭)
    prev = SimpleNamespace(
        period_start=datetime(2026, 7, 1, 15, 0, tzinfo=UTC),
        headline="h",
        outlook="o",
        key_events=[],
    )

    class _Repo:
        def get_previous_spotlight(self, **_: object) -> object:
            return prev

    monkeypatch.setattr(generator, "RunHistoryRepository", _Repo)

    # Act
    ctx = generator._load_previous_spotlight(
        pir_id="p", period_type="daily", before=datetime(2026, 7, 5, tzinfo=UTC)
    )

    # Assert
    assert ctx is not None
    assert ctx["period_label"] == "2026-07-02"


def test_pir_match_carries_report_anchor() -> None:
    row = {
        "article_id": "a",
        "title": "t",
        "url": "u",
        "feed_title": "f",
        "feed_url": "",
        "importance": "high",
        "posted_channel": None,
        "created_at": "2026-07-10T00:00:00+00:00",
        "published_at": "2026-07-01T00:00:00+00:00",
        "summary": "",
    }

    m = _to_pir_match(row, ("keywords",))  # type: ignore[arg-type]

    assert isinstance(m, PirMatch)
    assert m.created_at.startswith("2026-07-10")
    assert m.reported_at.startswith("2026-07-01")
