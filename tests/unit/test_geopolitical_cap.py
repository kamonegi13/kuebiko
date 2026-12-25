"""非サイバーの地政学・政策記事の重要度上限 (2026-10-24)。"""

from __future__ import annotations

import pytest

from src.cti.geopolitical_cap import cap_geopolitical_importance


@pytest.mark.parametrize("category", ["geopolitical", "policy"])
def test_high_noncyber_category_is_capped_to_medium(category: str) -> None:
    result = cap_geopolitical_importance("high", category)

    assert result.importance == "medium"
    assert result.would_cap is True
    assert result.applied is True


@pytest.mark.parametrize("category", ["apt", "vulnerability", "incident", "malware", "breach"])
def test_cyber_categories_are_never_capped(category: str) -> None:
    result = cap_geopolitical_importance("high", category)

    assert result.importance == "high"
    assert result.would_cap is False


@pytest.mark.parametrize("importance", ["medium", "low"])
def test_non_high_is_untouched(importance: str) -> None:
    result = cap_geopolitical_importance(importance, "geopolitical")  # type: ignore[arg-type]

    assert result.importance == importance
    assert result.would_cap is False


def test_cyber_evidence_keeps_high_even_in_geopolitical_category() -> None:
    # IOC / ATT&CK 手法を伴う記事 = 国家系のサイバー作戦。下げない
    result = cap_geopolitical_importance("high", "geopolitical", has_cyber_evidence=True)

    assert result.importance == "high"
    assert result.would_cap is False


def test_unknown_or_missing_category_is_not_capped() -> None:
    assert cap_geopolitical_importance("high", None).importance == "high"
    assert cap_geopolitical_importance("high", "other").importance == "high"


def test_category_match_is_case_insensitive() -> None:
    assert cap_geopolitical_importance("high", " Geopolitical ").importance == "medium"
