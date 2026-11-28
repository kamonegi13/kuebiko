"""PIR Daily Focus の厳格化 (``BRIEF_FOCUS_STRICT``、監査 P8) のテスト。"""

from __future__ import annotations

from typing import Any

import pytest

from src.digest import discord_brief

NEG = (
    "B社の記事は公式配布ファイルの改ざんを扱っており、広域に波及する連鎖侵害には当たらないため、"
    "本 SIR には該当しない。"
)


def _sec(title: str, summary: str, highs: int, *, with_count: bool = True) -> dict[str, Any]:
    matches = [{"title": "m", "importance": "high"} for _ in range(min(highs, 3))]
    sec: dict[str, Any] = {
        "title": title,
        "total": highs + 5,
        "summary": summary,
        "matches": matches,
    }
    if with_count:
        sec["high"] = highs
    return sec


@pytest.fixture
def strict(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BRIEF_FOCUS_STRICT", "1")


def test_off_keeps_negative_gist_and_any_high_is_red(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BRIEF_FOCUS_STRICT", raising=False)
    text = discord_brief._focus_variants([_sec("広域侵害", NEG, 3), _sec("一件", "事実。", 1)])[0]

    assert "該当しない" in text
    assert "🔴 2" in text


@pytest.mark.usefixtures("strict")
def test_negative_only_gist_is_not_red_and_not_shown() -> None:
    sections = [_sec("広域侵害", NEG, 5), _sec("サプライチェーン", "C社が改ざんを公表した。", 4)]

    text = discord_brief._focus_variants(sections)[0]

    assert "該当しない" not in text
    assert "広域侵害" not in text
    assert "🔴 **サプライチェーン**" in text
    assert "🔴 1" in text


@pytest.mark.usefixtures("strict")
def test_red_needs_threshold_high_matches() -> None:
    sections = [_sec("二件", "事実。", 2), _sec("三件", "事実。", 3)]

    text = discord_brief._focus_variants(sections)[0]

    assert "**三件**" in text
    assert "**二件**" not in text
    assert discord_brief.FOCUS_RED_MIN_HIGH == 3


@pytest.mark.usefixtures("strict")
def test_old_payload_without_high_count_uses_top_matches() -> None:
    assert discord_brief._is_red(_sec("x", "事実。", 3, with_count=False), strict=True)
    assert not discord_brief._is_red(_sec("x", "事実。", 2, with_count=False), strict=True)


@pytest.mark.usefixtures("strict")
def test_mixed_summary_skips_negative_sentence() -> None:
    gist = discord_brief._focus_gist(
        {"summary": f"{NEG}D社が侵害を公表した。", "matches": []}, strict=True
    )
    assert gist == "D社が侵害を公表した。"


def test_polite_negative_counts_as_not_applicable() -> None:
    assert discord_brief._all_not_applicable("この記事は本 SIR には該当しません。")
    assert not discord_brief._all_not_applicable("")
