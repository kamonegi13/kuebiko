# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
from __future__ import annotations

import pytest

from src.cti.jp_victim_floor import FloorResult, floor_jp_victim_importance
from src.tools.discord_publisher import Importance


def _f(
    imp: Importance = "low",
    iso: str | None = "JP",
    cat: str | None = "breach",
    typ: str | None = "breaking",
    m: str = "1",
    title: str = "通販サイトへの不正アクセスで個人情報漏えい",
) -> FloorResult:
    return floor_jp_victim_importance(
        imp, victim_country_iso=iso, category=cat, article_type=typ, title=title, mode_override=m
    )


def test_raises_low_jp_breach_to_medium() -> None:
    r = _f()
    assert (r.importance, r.would_floor, r.applied) == ("medium", True, True)


@pytest.mark.parametrize(
    ("imp", "iso", "cat", "typ"),
    [
        ("medium", "JP", "breach", "breaking"),
        ("high", "JP", "breach", "breaking"),
        ("low", "US", "breach", "breaking"),
        ("low", None, "breach", "breaking"),
        ("low", "JP", "geopolitical", "breaking"),
        ("low", "JP", "breach", "opinion"),
        ("low", "JP", "breach", "recap"),
    ],
)
def test_untouched_outside_conditions(imp: Importance, iso: str | None, cat: str, typ: str) -> None:
    r = _f(imp, iso, cat, typ)
    assert (r.importance, r.would_floor) == (imp, False)


def test_shadow_counts_without_changing() -> None:
    r = _f(m="shadow")
    assert (r.importance, r.would_floor, r.applied) == ("low", True, False)


def test_on_by_default_and_can_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JP_VICTIM_IMPORTANCE_FLOOR", raising=False)
    r = floor_jp_victim_importance(
        "low",
        victim_country_iso="JP",
        category="incident",
        article_type="breaking",
        title="国内企業への不正アクセスで個人情報漏えい",
    )
    assert (r.importance, r.would_floor, r.applied) == ("medium", True, True)
    monkeypatch.setenv("JP_VICTIM_IMPORTANCE_FLOOR", "0")
    r_off = floor_jp_victim_importance(
        "low",
        victim_country_iso="JP",
        category="incident",
        article_type="breaking",
        title="国内企業への不正アクセスで個人情報漏えい",
    )
    assert (r_off.importance, r_off.would_floor, r_off.applied) == ("low", False, False)


@pytest.mark.parametrize(
    "title",
    [
        "業務用USBメモリが所在不明に",
        "テストデータを誤送信",
        "職員が共有フォルダに不正アクセス",
        "設定不備で閲覧可能に",
    ],
)
def test_non_attack_mishaps_untouched(title: str) -> None:
    assert _f(title=title).would_floor is False
