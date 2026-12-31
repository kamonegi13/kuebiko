"""P0-04: モデルの照合 (組織名の SFT 判定 / pair の判定器)。

assign_model_probe.json は P1-03 で退役済み。
"""

from __future__ import annotations

import pytest

from src.eventnews import pair_model
from src.eventnews.pair_model import PairModel, pair_llm_mismatch
from src.tools.model_tiers import Step
from src.tools.task_prefix import is_prefix_trained


class TestIsPrefixTrained:
    @pytest.mark.parametrize(
        "model",
        ["kuebiko-sft:s23i", "kuebiko-sft:s24ci65", "kuebiko-sft:s24bi50", "kuebiko-sft:n19"],
    )
    def test_exact_and_family_match(self, model: str) -> None:
        assert is_prefix_trained(model)

    @pytest.mark.parametrize("model", ["gemma4:26b", "kuebiko-sft:26b", "kuebiko-sft:s17"])
    def test_untrained_models_are_not_matched(self, model: str) -> None:
        assert not is_prefix_trained(model)

    def test_env_extra_tag_is_matched(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SFT_TASK_PREFIX_MODELS", "kuebiko-sft:tmp1")
        assert is_prefix_trained(" kuebiko-sft:tmp1 ")


class TestOrgIdentityRefusesFamily:
    @pytest.mark.asyncio
    async def test_s24_family_judge_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from src.config_loader import AppConfig
        from src.eventnews import org_identity as oi

        monkeypatch.setattr(
            oi, "resolve_step_model", lambda step, db_path=None: "kuebiko-sft:s24ci65"
        )

        async def must_not_run(*_: object, **__: object) -> dict[str, float]:
            raise AssertionError("SFT 系統で判定してはならない")

        monkeypatch.setattr(oi, "probe_choice", must_not_run)
        assert await oi.judge_name_pair("A", "a", "B", "b", config=AppConfig()) is None


def _pair(trained: tuple[str, ...]) -> PairModel:
    return PairModel(
        feature_names=("a",),
        threshold_llm_on=0.5,
        threshold_llm_off=0.5,
        _trees=(),
        trained_llm_models=trained,
    )


class TestPairLlmCheck:
    def test_empty_declaration_never_mismatches(self) -> None:
        assert not pair_llm_mismatch(_pair(()), "kuebiko-sft:s23i")

    def test_declared_and_actual_equal(self) -> None:
        assert not pair_llm_mismatch(_pair(("kuebiko-sft:s23i",)), " kuebiko-sft:s23i ")

    def test_declared_and_actual_differ(self) -> None:
        assert pair_llm_mismatch(_pair(("kuebiko-sft:s23i",)), "kuebiko-sft:s24ci65")

    def test_warning_does_not_raise(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import src.tools.model_tiers as mt

        monkeypatch.setattr(mt, "resolve_step_model", lambda step, **_: "gemma4:26b")
        pair_model.warn_on_pair_llm_mismatch(_pair(("kuebiko-sft:s23i",)))

    def test_off_skips_resolution(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import src.tools.model_tiers as mt

        def boom(step: Step, **_: object) -> str:
            raise AssertionError("off では解決しない")

        monkeypatch.setattr(mt, "resolve_step_model", boom)
        monkeypatch.setenv("PAIR_MODEL_CHECK", "off")
        pair_model.warn_on_pair_llm_mismatch(_pair(("x",)))

    def test_real_pair_json_declares_its_judge(self) -> None:
        """本物の JSON: 11-17 の S 切替から、特徴量を作った判定器を宣言する。"""
        pair_model.load_model.cache_clear()
        model = pair_model.load_model()
        assert model is not None
        assert len(model.trained_llm_models) == 1
        assert not pair_model.pair_llm_mismatch(model, model.trained_llm_models[0])


class TestPairLlmFailClosed:
    """PAIR_MODEL_CHECK=fail: 学習時の判定器と実割当が食い違えば LLM を使わない。"""

    def _resolve(self, monkeypatch: pytest.MonkeyPatch, actual: str) -> None:
        import src.tools.model_tiers as mt

        monkeypatch.setattr(mt, "resolve_step_model", lambda step, **_: actual)

    def test_warn_default_keeps_llm_on_mismatch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Arrange
        monkeypatch.delenv("PAIR_MODEL_CHECK", raising=False)
        self._resolve(monkeypatch, "kuebiko-sft:s26")
        # Act / Assert
        assert pair_model.llm_allowed(_pair(("kuebiko-sft:s23i",)))

    def test_fail_blocks_llm_on_mismatch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PAIR_MODEL_CHECK", "fail")
        self._resolve(monkeypatch, "kuebiko-sft:s26")
        assert not pair_model.llm_allowed(_pair(("kuebiko-sft:s23i",)))

    def test_fail_allows_when_declared_matches(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PAIR_MODEL_CHECK", "fail")
        self._resolve(monkeypatch, "kuebiko-sft:s26")
        assert pair_model.llm_allowed(_pair(("kuebiko-sft:s26",)))

    def test_fail_blocks_when_declaration_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """fail は宣言の無いモデル (不明) も通さない — 照合できないものは閉じる側へ。"""
        monkeypatch.setenv("PAIR_MODEL_CHECK", "fail")
        self._resolve(monkeypatch, "kuebiko-sft:s23i")
        assert not pair_model.llm_allowed(_pair(()))

    def test_fail_blocks_when_resolution_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import src.tools.model_tiers as mt

        def boom(step: Step, **_: object) -> str:
            raise RuntimeError("db down")

        monkeypatch.setattr(mt, "resolve_step_model", boom)
        monkeypatch.setenv("PAIR_MODEL_CHECK", "fail")
        assert not pair_model.llm_allowed(_pair(("kuebiko-sft:s23i",)))

    def test_no_model_allows_llm(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """モデルが無いときは決定論へ退避するので、照合は通す。"""
        monkeypatch.setenv("PAIR_MODEL_CHECK", "fail")
        assert pair_model.llm_allowed(None)
