"""claim の裏付け判定 (FA) の印は s27 系統だけに付く (印は学習と本番で一致させる)。"""

from __future__ import annotations

import pytest

from src.tools.model_tiers import Step
from src.tools.task_prefix import STEP_TRAINED_ONLY_FAMILIES, prefix_for, with_task_prefix

MARKER = "[task: claim_support]\n"
S27 = "kuebiko-sft:s27"
STEP = Step.PIR_FOCUS_CLAIM_JUDGE
PRODUCTION_MODELS = (
    "kuebiko-sft:s26r",
    "kuebiko-sft:s26",
    "kuebiko-sft:s24ci65",
    "kuebiko-sft:n20rd",
    "gemma4:26b",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SFT_TASK_PREFIX_MODELS", raising=False)


def test_s27_family_is_registered_for_claim_support() -> None:
    assert STEP_TRAINED_ONLY_FAMILIES[STEP] == (S27,)


@pytest.mark.parametrize("model", [None, *PRODUCTION_MODELS])
def test_production_models_get_no_marker(model: str | None) -> None:
    assert prefix_for(STEP, model) == ""
    if model:
        assert with_task_prefix("Q", STEP, model) == "Q"


def test_s27_gets_marker_only_after_it_is_trained_prefix_registered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 登録簿へ足すまでは印なし (今と同一)
    assert prefix_for(STEP, S27) == ""
    monkeypatch.setenv("SFT_TASK_PREFIX_MODELS", S27)
    assert prefix_for(STEP, S27) == MARKER
    assert prefix_for(STEP, "kuebiko-sft:s27i65") == ""  # 一時タグは登録簿の完全一致が無い
    assert with_task_prefix("Q", STEP, S27) == MARKER + "Q"
    assert prefix_for(STEP, "kuebiko-sft:s26r") == ""


SCOPE_STEP = Step.ARTICLE_SCOPE_JUDGE
SCOPE_MARKER = "[task: article_scope]\n"


def test_article_scope_family_is_registered() -> None:
    assert STEP_TRAINED_ONLY_FAMILIES[SCOPE_STEP] == (S27,)


@pytest.mark.parametrize("model", [None, *PRODUCTION_MODELS])
def test_article_scope_production_models_get_no_marker(model: str | None) -> None:
    assert prefix_for(SCOPE_STEP, model) == ""


def test_article_scope_marker_only_for_registered_s27(monkeypatch: pytest.MonkeyPatch) -> None:
    assert prefix_for(SCOPE_STEP, S27) == ""
    monkeypatch.setenv("SFT_TASK_PREFIX_MODELS", S27)
    assert prefix_for(SCOPE_STEP, S27) == SCOPE_MARKER
    assert prefix_for(SCOPE_STEP, "kuebiko-sft:s26r") == ""
