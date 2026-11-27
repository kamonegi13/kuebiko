"""事象ニュースの数値照合 (fact_anchor.numeric_values) の日本語の桁の重ね・範囲の共有の桁 (n21)。"""

from __future__ import annotations

import pytest

from src.eventnews.fact_anchor import numeric_values, unsupported_numbers


@pytest.mark.parametrize(
    ("text", "source"),
    [
        ("メール約16,000件が流出", "メール約1万6000件が流出したおそれ"),
        ("メール約1万6000件", "about 16,000 emails"),
        ("売上高 2 億 1,770 万ドル", "revenue of $217.7 million"),
        ("5 億 6,000 万人分", "560 million customers"),
        ("300 万〜700 万のアカウント", "apps collectively have 3 to 7 million active accounts"),
        ("300 万〜700 万", "between 3-7 million users"),
        ("3,000 万〜5,000 万ドル", "estimated at 30 to 50 million dollars"),
        ("3億5000万2000", "350,002,000"),
    ],
)
def test_supported_numbers(text: str, source: str) -> None:
    assert unsupported_numbers(text, source) == set()


def test_compound_folds_to_single_value() -> None:
    assert numeric_values("約1万6000件", checked_only=True) == {"16000"}


def test_wrong_number_still_caught() -> None:
    assert unsupported_numbers("約1万7000件", "約1万6000件") == {"17000"}
    assert unsupported_numbers("400 万〜700 万", "3 to 7 million") == {"4000000"}


def test_non_decreasing_units_and_ranges_are_not_folded() -> None:
    assert numeric_values("10万〜20万", checked_only=True) == {"100000", "200000"}
    # 万の後の数が 1 万以上なら重ねた数とみなさない
    assert "26000" not in numeric_values("1万16000", checked_only=True)


def test_dates_unchanged() -> None:
    assert numeric_values("2026年10月18日", checked_only=True) == {"2026", "18", "10"}
