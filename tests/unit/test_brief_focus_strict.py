"""PIR Daily Focus の厳格化 (常時 ON) のテスト。"""

from __future__ import annotations

from typing import Any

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


def test_negative_only_gist_is_not_red_and_not_shown() -> None:
    sections = [_sec("広域侵害", NEG, 5), _sec("サプライチェーン", "C社が改ざんを公表した。", 4)]

    text = discord_brief._focus_variants(sections)[0]

    assert "該当しない" not in text
    assert "広域侵害" not in text
    assert "🔴 **サプライチェーン**" in text
    assert "🔴 1" in text


def test_red_needs_threshold_high_matches() -> None:
    sections = [_sec("二件", "事実。", 2), _sec("三件", "事実。", 3)]

    text = discord_brief._focus_variants(sections)[0]

    assert "**三件**" in text
    assert "**二件**" not in text
    assert discord_brief.FOCUS_RED_MIN_HIGH == 3


def test_old_payload_without_high_count_uses_top_matches() -> None:
    assert discord_brief._is_red(_sec("x", "事実。", 3, with_count=False))
    assert not discord_brief._is_red(_sec("x", "事実。", 2, with_count=False))


def test_mixed_summary_skips_negative_sentence() -> None:
    gist = discord_brief._focus_gist({"summary": f"{NEG}D社が侵害を公表した。", "matches": []})
    assert gist == "D社が侵害を公表した。"


def test_polite_negative_counts_as_not_applicable() -> None:
    assert discord_brief._all_not_applicable("この記事は本 SIR には該当しません。")
    assert not discord_brief._all_not_applicable("")
