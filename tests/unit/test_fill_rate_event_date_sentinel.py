"""fill-rate の番兵 event_date_cyber は basis=reported の行を分子に数えない (T14)。"""

from __future__ import annotations

from src.ui.services.fill_rate_audit import METRICS


def test_event_date_cyber_excludes_reported_basis() -> None:
    metric = next(m for m in METRICS if m.key == "event_date_cyber")

    assert "event_date_basis" in metric.condition
    assert "'reported'" in metric.condition
