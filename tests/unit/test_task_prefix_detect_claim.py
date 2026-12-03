"""detect の書き手 (DETECT_CLAIM_WRITE) の印は s26 系統だけ ``[task: detect_claim]`` (12-03)。

s26r は「塊 → claim 1 文」を ``[task: detect_claim]`` で学習したが、登録簿の未学習 step に
DETECT_CLAIM_WRITE が入っていたため本番は印なしで書かせていた。他のモデルは不変。
"""

from __future__ import annotations

import pytest

from src.tools.model_tiers import Step
from src.tools.task_prefix import prefix_for, untrained_steps_for, with_task_prefix

_MARK = "[task: detect_claim]\n"
_S26_TAGS = ("kuebiko-sft:s26r", "kuebiko-sft:s26r2", "kuebiko-sft:s26ri65")


@pytest.mark.parametrize("tag", _S26_TAGS)
def test_s26_family_gets_detect_claim_marker(tag: str) -> None:
    assert prefix_for(Step.DETECT_CLAIM_WRITE, tag) == _MARK
    assert with_task_prefix("本文", Step.DETECT_CLAIM_WRITE, tag) == _MARK + "本文"
    assert Step.DETECT_CLAIM_WRITE not in untrained_steps_for(tag)


@pytest.mark.parametrize("tag", _S26_TAGS)
def test_s26_other_untrained_steps_stay_unmarked(tag: str) -> None:
    """detect の選定 (SYNTHESIS_DETECT) は s26 も学習していない = 印なしのまま。"""
    assert with_task_prefix("本文", Step.SYNTHESIS_DETECT, tag) == "本文"
    assert Step.SYNTHESIS_DETECT in untrained_steps_for(tag)
    assert with_task_prefix("本文", Step.TRIAGE, tag) == "[task: triage]\n本文"


@pytest.mark.parametrize(
    "tag",
    (
        "kuebiko-sft:s24",
        "kuebiko-sft:s24c",
        "kuebiko-sft:s24ci65",
        "kuebiko-sft:s25",
        "kuebiko-sft:s25i65",
        "gemma4:26b",
    ),
)
def test_other_models_keep_current_behaviour(tag: str) -> None:
    assert with_task_prefix("本文", Step.DETECT_CLAIM_WRITE, tag) == "本文"
    assert prefix_for(Step.DETECT_CLAIM_WRITE, tag) != _MARK


def test_s23i_keeps_borrowed_detect_marker() -> None:
    assert with_task_prefix("本文", Step.DETECT_CLAIM_WRITE, "kuebiko-sft:s23i") == (
        "[task: detect]\n本文"
    )


def test_marker_not_duplicated() -> None:
    once = with_task_prefix("本文", Step.DETECT_CLAIM_WRITE, "kuebiko-sft:s26r")
    assert with_task_prefix(once, Step.DETECT_CLAIM_WRITE, "kuebiko-sft:s26r") == once
