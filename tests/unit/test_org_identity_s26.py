"""組織名の別名の判定の s26 対応 (v2 文面・印つき SFT 判定は常時 ON)。"""

from __future__ import annotations

import pytest

from src.config_loader import AppConfig
from src.eventnews import org_identity as oi
from src.tools import decision_probe
from src.tools.model_tiers import Step
from src.tools.task_prefix import prefix_for

S26 = "kuebiko-sft:s26"
MARKER = "[task: org_identity]\n"
_ARGS = ("名A", "文A。", "名B", "文B。")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SFT_TASK_PREFIX_MODELS", raising=False)


class TestOrgQuestionV2:
    def test_v2_adds_parent_and_operator_criteria(self) -> None:
        q = oi.same_org_question(*_ARGS)
        assert oi.OPUS_SAME_ORG_CRITERIA in q
        assert "親会社と子会社" in q and "別の組織" in q
        assert q != oi.same_org_question(*_ARGS, v2=False)

    def test_v2_caution_matches_opus_criteria_for_both_questions(self) -> None:
        for q in (oi.same_event_question(*_ARGS), oi.same_org_question(*_ARGS)):
            assert "名前そのものが同じ組織を指す" not in q
            assert "親会社・子会社・運営会社とそのサービス名" in q
            assert "別々の被害者" in q


class TestMarker:
    def test_marker_is_empty_for_models_not_trained_on_it(self) -> None:
        for model in ("kuebiko-sft:s24ci65", "kuebiko-sft:s23i", "gemma4:26b"):
            assert prefix_for(Step.ORG_IDENTITY_JUDGE, model) == ""

    def test_marker_applies_to_registered_s26r(self) -> None:
        # 11-17 に s26r を登録 (前方一致) — 学習時と同じ印が付く
        assert prefix_for(Step.ORG_IDENTITY_JUDGE, "kuebiko-sft:s26r") == MARKER

    def test_marker_applies_only_to_s26_family_once_enabled(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SFT_TASK_PREFIX_MODELS", f"{S26},kuebiko-sft:s24ci65")
        assert prefix_for(Step.ORG_IDENTITY_JUDGE) == MARKER
        assert prefix_for(Step.ORG_IDENTITY_JUDGE, S26) == MARKER
        assert prefix_for(Step.ORG_IDENTITY_JUDGE, "kuebiko-sft:s24ci65") == ""

    def test_probe_prompt_carries_marker_inside_user_turn(self) -> None:
        prompt = decision_probe._json_biased_prompt("Q?", ("Yes", "No"), MARKER)
        assert prompt.startswith(f"<start_of_turn>user\n{MARKER}Q?")
        plain = decision_probe._json_biased_prompt("Q?", ("Yes", "No"))
        assert plain.startswith("<start_of_turn>user\nQ?")


class TestSftJudgeFlag:
    @staticmethod
    def _wire(monkeypatch: pytest.MonkeyPatch, model: str) -> list[str]:
        monkeypatch.setattr(oi, "resolve_step_model", lambda step, db_path=None: model)
        monkeypatch.setattr(oi, "effective_threshold", lambda *a, **k: 0.0)
        questions: list[str] = []

        async def fake(
            step: object, question: str, choices: tuple[str, ...], **_: object
        ) -> dict[str, float]:
            questions.append(question)
            return {"Yes": 0.99, "No": 0.01}

        monkeypatch.setattr(oi, "probe_choice", fake)
        return questions

    @pytest.mark.asyncio
    async def test_allows_s26_but_not_other_sft(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SFT_TASK_PREFIX_MODELS", S26)
        questions = self._wire(monkeypatch, S26)
        margin = await oi.judge_name_pair(*_ARGS, config=AppConfig())
        assert margin is not None and margin > 0 and len(questions) == 2

        questions = self._wire(monkeypatch, "kuebiko-sft:s23i")
        assert await oi.judge_name_pair(*_ARGS, config=AppConfig()) is None
        assert questions == []
