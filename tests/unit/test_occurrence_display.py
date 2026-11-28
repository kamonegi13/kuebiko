"""発生の確度と帰属の確度の表示の分離 (SYNTHESIS_OCCURRENCE_DISPLAY、出力監査 11-28 P2)。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from src.synthesis.grounded.occurrence_display import (
    case_confidence_text,
    occurrence_label,
)
from src.synthesis.grounded.pattern_case import PatternCase
from src.synthesis.grounded.pattern_sections import _case_line
from src.synthesis.grounded.slot_render import certainty_sentence
from tests.unit.n20_t5_fixtures import judgment

BASIS = "ACH=low / source_basis=high / 発生: 確認済 (被害組織の公表)"


def _case(occ: str) -> PatternCase:
    return PatternCase(
        judgment_ids=("j1",),
        title="架空社が不正アクセスを公表",
        claims=("架空社が不正アクセスを公表した",),
        delta_type="opened",
        confidence="low",
        is_s3=False,
        is_japan=True,
        occurrence=occ,
    )


def test_occurrence_label_reads_basis() -> None:
    assert occurrence_label(BASIS) == "被害組織の公表"
    assert occurrence_label("ACH=low / source_basis=high") == ""


def test_flag_off_keeps_legacy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SYNTHESIS_OCCURRENCE_DISPLAY", raising=False)
    assert _case_line(_case("被害組織の公表")) == "- 架空社が不正アクセスを公表 (新規・低確度)"
    j = replace(judgment("j1", confidence="low"), confidence_basis=BASIS)
    assert certainty_sentence(j).startswith("見立ては")


def test_flag_on_splits_occurrence_and_attribution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNTHESIS_OCCURRENCE_DISPLAY", "1")
    assert (
        _case_line(_case("被害組織の公表"))
        == "- 架空社が不正アクセスを公表 (新規・発生: 被害組織の公表・帰属: 低確度)"
    )
    assert _case_line(_case("")) == "- 架空社が不正アクセスを公表 (新規・低確度)"
    j = replace(judgment("j1", confidence="low"), confidence_basis=BASIS)
    text = certainty_sentence(j)
    assert text.startswith("発生は被害組織の公表で確認されている。")
    assert "帰属・動機の見立ては" in text
    assert "否定できない" not in text


def test_flag_on_hides_occurrence_doubting_hypothesis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNTHESIS_OCCURRENCE_DISPLAY", "1")
    j = replace(
        judgment("j1", confidence="low"),
        confidence_basis=BASIS,
        leading_hypothesis="unverified_or_false",
    )
    assert certainty_sentence(j) == "発生は被害組織の公表で確認されている。"


def test_no_mark_is_unchanged_even_when_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNTHESIS_OCCURRENCE_DISPLAY", "1")
    j = judgment("j1", confidence="moderate")
    assert certainty_sentence(j).startswith("見立ては")
    assert case_confidence_text("moderate", "") == "中確度"


def test_rest_closing_count_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """出力監査 11-28 P17: 自動の収束は「そのほかの動き」で件数の 1 行に畳む (旗 1)。"""
    from src.synthesis.grounded.pattern_sections import _rest_block

    rest = (replace(_case(""), delta_type="closing", title="古い情勢"), _case(""))
    monkeypatch.delenv("SYNTHESIS_REST_CLOSING_COUNT", raising=False)
    assert "古い情勢 (収束・低確度)" in _rest_block(rest)
    monkeypatch.setenv("SYNTHESIS_REST_CLOSING_COUNT", "1")
    block = _rest_block(rest)
    assert "古い情勢" not in block
    assert "新しい根拠の途絶で収束した情勢 1 件" in block
    assert "架空社が不正アクセスを公表" in block
    only_closing = _rest_block(rest[:1])
    assert only_closing.startswith("そのほかの動き:")
