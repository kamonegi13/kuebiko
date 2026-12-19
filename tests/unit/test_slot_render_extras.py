"""SLOT_RENDER の補助 (言い換えの除去・監視指標の束ね)。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from src.synthesis.grounded import slot_render
from src.synthesis.grounded.slot_render_extras import (
    first_sentence,
    is_near_duplicate,
)
from tests.unit.n20_t5_fixtures import estimate, judgment

PARAPHRASES = [
    ("製造業を狙う侵入が拡大している", "製造業を標的とした侵入の拡大が続いている"),
    (
        "国家支援とみられる組織がVPN機器の脆弱性を悪用し、製造業の企業へ侵入を続けている",
        "VPN機器の脆弱性を悪用した製造業への侵入が続いている",
    ),
]
DIFFERENT = [
    (
        "製造業を狙う侵入が拡大している",
        "同種の侵入の再発に備え、VPN機器のパッチ適用を優先する必要がある",
    ),
    ("製造業を狙う侵入が拡大している", "国内の部品供給網に停止リスクが波及する恐れがある"),
    ("ランサムウェア攻撃で病院の業務が停止した", "同様の攻撃に備えバックアップの隔離を確認すべき"),
]


@pytest.mark.parametrize(("a", "b"), PARAPHRASES)
def test_paraphrase_is_duplicate(a: str, b: str) -> None:
    assert is_near_duplicate(a, b)


@pytest.mark.parametrize(("a", "b"), DIFFERENT)
def test_different_implication_is_kept(a: str, b: str) -> None:
    assert not is_near_duplicate(a, b)


def test_empty_is_not_duplicate() -> None:
    assert not is_near_duplicate("", "abc")


def test_first_sentence_cuts() -> None:
    assert first_sentence("一文目。二文目。") == "一文目"
    long = "あ" * 50 + "、" + "い" * 100 + "。"
    assert first_sentence(long) == "あ" * 50 + "…"
    assert first_sentence("い" * 130) == "い" * 120 + "…"


def test_dedup_flag_drops_duplicate_implication(monkeypatch: pytest.MonkeyPatch) -> None:
    j = judgment("s-x")
    world, imp = PARAPHRASES[0]
    off = slot_render.render_judgment(j, world, imp, with_delta=False)
    monkeypatch.setenv("SLOT_RENDER_DEDUP", "1")
    on = slot_render.render_judgment(j, world, imp, with_delta=False)
    assert off.endswith(imp + "。")
    assert imp not in on and "可能性" in on  # 確度の文は残る
    kept = slot_render.render_judgment(j, world, DIFFERENT[0][1], with_delta=False)
    assert kept.endswith(DIFFERENT[0][1] + "。")


def test_dedup_flag_headline(monkeypatch: pytest.MonkeyPatch) -> None:
    head = replace(estimate().judgments[0], implication="製造業を標的とした侵入の拡大が続いている")
    clause = "製造業を狙う侵入が拡大している"
    off = slot_render._headline(clause, head, {"banned_replaced": 0})
    monkeypatch.setenv("SLOT_RENDER_DEDUP", "1")
    on = slot_render._headline(clause, head, {"banned_replaced": 0})
    assert head.implication in off and head.implication not in on
    assert "可能性" in on


def test_indicator_line_groups_by_judgment_and_dedupes() -> None:
    from src.synthesis.grounded.slot_render_extras import indicator_line

    line = indicator_line(
        "開いている監視指標",
        [
            ("架空社 A の侵害。続き", ["リークサイト掲載", "身代金要求"]),
            ("架空社 B の脆弱性の悪用", ["リークサイト 掲載", "修正版の公開"]),
            ("指標のない判定", []),
        ],
        5,
    )
    assert line == (
        "開いている監視指標: 「架空社 A の侵害」: リークサイト掲載、身代金要求"
        " / 「架空社 B の脆弱性の悪用」: 修正版の公開。"
    )


def test_indicator_line_empty_and_budget() -> None:
    from src.synthesis.grounded.slot_render_extras import indicator_line

    assert indicator_line("x", [("t", [])], 5) == ""
    assert indicator_line("x", [("t", ["a1", "a2", "a3"])], 2) == "x: 「t」: a1、a2。"
