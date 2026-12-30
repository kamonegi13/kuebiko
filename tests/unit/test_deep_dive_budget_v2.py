"""WF-2-09a: DEEP_DIVE_BUDGET_V2 unit tests (pool 60->100, L1 budget 12k->24k)."""

from __future__ import annotations

import pytest

from src.digest.db_filter import (
    RUBRIC_POOL_MAX,
    RUBRIC_POOL_MAX_V2,
    effective_rubric_pool_max,
)
from src.digest.llm_digest import _summary_chars_per_item


def test_deep_dive_budget_v2_flag_off_keeps_legacy_60_and_12k(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEP_DIVE_BUDGET_V2", "0")
    assert effective_rubric_pool_max() == RUBRIC_POOL_MAX == 60
    assert _summary_chars_per_item(40) == 300


def test_deep_dive_budget_v2_flag_on_expands_to_100_and_24k(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEP_DIVE_BUDGET_V2", "1")
    assert effective_rubric_pool_max() == RUBRIC_POOL_MAX_V2 == 100
    assert _summary_chars_per_item(40) == 600
