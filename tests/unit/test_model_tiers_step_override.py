"""step 単位のモデル割当 (step override) のテスト。

2 族分割 (2026-09-06、docs/research/llm_training/SYNTHESIS.md §8): 特化 SFT モデルは
ティアより細かい粒度で効く — 同じ fast ティアでも triage/article_summary は S 族、
pir_llm_judge 等は当面 base のまま。ティア一括割当では表現できないため、
model_tiers config doc 内の予約キー ``step:<step名>`` で step 単位の上書きを持つ。

設計上の不変条件:
- 予約キーは **フラット** (``step:triage``)。ネスト dict は ``_load_tier_map`` の
  str→str フィルタで黙って落ちるため使わない。
- override 不在・空文字は従来どおりティア解決 (挙動保存 = 既存環境で migration 不要)。
- 保存検証は未知 step 名を拒否し (typo の fail-fast)、中華系 denylist は
  ティア割当と同じ 3 層で効く。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.storage.config_store import save_config
from src.tools.llm_client import OllamaClient
from src.tools.model_registry import RESIDENT_SLOTS
from src.tools.model_tiers import (
    MODEL_TIERS_CONFIG_KEY,
    Step,
    build_llm_for,
    invalidate_model_tiers_cache,
    load_step_overrides,
    resolve_step_model,
    validate_model_tiers,
)


@pytest.fixture(autouse=True)
def _legacy_flag_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_REGISTRY_ENFORCE", "0")
    monkeypatch.setenv("MODEL_RESIDENT_ENFORCE", "0")


def _unwrap(client: Any) -> Any:
    """課題の接頭辞・来歴 wrapper を剥がして内側の client を取り出す。"""
    from src.tools.provenance_client import ProvenanceClient
    from src.tools.task_prefix import TaskPrefixClient

    while isinstance(client, (TaskPrefixClient, ProvenanceClient)):
        client = client._inner  # noqa: SLF001
    return client


def _cfg() -> Any:
    class _Cfg:
        ollama_base_url = "http://localhost:11434"
        claude_code_bridge_url = "http://host.docker.internal:8010"
        anthropic_api_key = ""

    return _Cfg()


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("MODEL_TIERS_CONFIG_DB", raising=False)
    invalidate_model_tiers_cache()
    yield tmp_path / "test_step_override.db"
    invalidate_model_tiers_cache()


_S_SLOT = RESIDENT_SLOTS["S"]
_N_SLOT = RESIDENT_SLOTS["N"]


class TestResolveStepModel:
    def test_without_override_falls_back_to_tier(self, db_path: Path) -> None:
        # override 未設定 = 従来のティア解決 (挙動保存)
        assert resolve_step_model(Step.TRIAGE, db_path=db_path) == _S_SLOT
        assert resolve_step_model(Step.PIR_SPOTLIGHT, db_path=db_path) == _N_SLOT

    def test_override_wins_over_tier(self, db_path: Path) -> None:
        save_config(
            MODEL_TIERS_CONFIG_KEY,
            {"step:triage": "kuebiko-sft:s1", "step:pir_spotlight": "kuebiko-sft:26b"},
            db_path=db_path,
        )
        invalidate_model_tiers_cache()
        assert resolve_step_model(Step.TRIAGE, db_path=db_path) == "kuebiko-sft:s1"
        assert resolve_step_model(Step.PIR_SPOTLIGHT, db_path=db_path) == "kuebiko-sft:26b"
        # override の無い step は同ティアでもティア割当のまま
        assert resolve_step_model(Step.ARTICLE_SUMMARY, db_path=db_path) == _S_SLOT
        assert resolve_step_model(Step.EVENT_NEWS, db_path=db_path) == _N_SLOT

    def test_pair_judge_has_own_step_and_ignores_triage_override(self, db_path: Path) -> None:
        """pair 判定が Step.TRIAGE 借用で triage の s1 上書きを黙って継承していた (2026-09-08)。

        LLM を呼ぶ処理は自分の Step を持つ (借用禁止) — 専用 step は triage の
        上書きに影響されず fast ティア既定 (base) に解決されること。
        """
        from src.tools.model_tiers import STEP_REGISTRY, Tier

        assert STEP_REGISTRY[Step.PAIR_JUDGE].tier is Tier.FAST
        assert STEP_REGISTRY[Step.PAIR_JUDGE].timeout_seconds == 120.0
        # event_kind も同じ借用欠陥があった。kind は ML pair モデルの特徴量で、
        # ML は base 産の kind で学習済み — 供給元の無断シフトを許さない。
        assert STEP_REGISTRY[Step.EVENT_KIND].tier is Tier.FAST
        save_config(MODEL_TIERS_CONFIG_KEY, {"step:triage": "kuebiko-sft:s1"}, db_path=db_path)
        invalidate_model_tiers_cache()
        assert resolve_step_model(Step.TRIAGE, db_path=db_path) == "kuebiko-sft:s1"
        assert resolve_step_model(Step.PAIR_JUDGE, db_path=db_path) == _S_SLOT
        assert resolve_step_model(Step.EVENT_KIND, db_path=db_path) == _S_SLOT

    def test_empty_override_means_absent(self, db_path: Path) -> None:
        # 空文字 = 解除 (UI で消したときの表現)。ティアに戻る。
        save_config(MODEL_TIERS_CONFIG_KEY, {"step:triage": ""}, db_path=db_path)
        invalidate_model_tiers_cache()
        assert resolve_step_model(Step.TRIAGE, db_path=db_path) == _S_SLOT


class TestBuildLlmForUsesOverride:
    def test_build_llm_for_resolves_step_override(self, db_path: Path) -> None:
        save_config(MODEL_TIERS_CONFIG_KEY, {"step:triage": "kuebiko-sft:s1"}, db_path=db_path)
        invalidate_model_tiers_cache()
        llm = build_llm_for(Step.TRIAGE, _cfg(), db_path=db_path)
        assert isinstance(_unwrap(llm), OllamaClient)
        assert llm.model == "kuebiko-sft:s1"
        # 同ティアの他 step は巻き込まれない
        other = build_llm_for(Step.ARTICLE_SUMMARY, _cfg(), db_path=db_path)
        assert other.model == _S_SLOT


class TestLoadStepOverrides:
    def test_returns_only_step_keys(self, db_path: Path) -> None:
        save_config(
            MODEL_TIERS_CONFIG_KEY,
            {"fast": "gemma4:26b", "step:triage": "kuebiko-sft:s1", "step:event_news": ""},
            db_path=db_path,
        )
        invalidate_model_tiers_cache()
        # UI GET 用: 空文字 (解除) は返さない
        assert load_step_overrides(db_path=db_path) == {"triage": "kuebiko-sft:s1"}


class TestValidation:
    def test_valid_override_passes(self) -> None:
        raw = dict(_BASE_TIERS, **{"step:triage": "kuebiko-sft:s1"})
        assert validate_model_tiers(raw) == []

    def test_unknown_step_name_rejected(self) -> None:
        raw = dict(_BASE_TIERS, **{"step:no_such_step": "gemma4:26b"})
        errs = validate_model_tiers(raw)
        assert any("no_such_step" in e for e in errs)

    def test_embed_step_not_overridable(self) -> None:
        raw = dict(_BASE_TIERS, **{"step:embed": "gemma4:26b"})
        errs = validate_model_tiers(raw)
        assert any("embed" in e for e in errs)

    def test_forbidden_model_rejected_in_override(self) -> None:
        # 中華系 denylist はティア割当と同じく step override にも効く (CLAUDE.md §4)
        raw = dict(_BASE_TIERS, **{"step:triage": "qwen2:7b"})
        errs = validate_model_tiers(raw)
        assert errs != []

    def test_empty_override_allowed(self) -> None:
        # 空文字 = 解除は保存可
        raw = dict(_BASE_TIERS, **{"step:triage": ""})
        assert validate_model_tiers(raw) == []

    def test_non_string_override_rejected(self) -> None:
        raw = dict(_BASE_TIERS, **{"step:triage": 123})
        errs = validate_model_tiers(raw)
        assert any("triage" in e for e in errs)


class TestLocalFallbackOverride:
    """外部主腕のローカル fallback を設定可能にする (2026-09-06)。

    運用意図: narrative 主腕は外部 Sonnet のまま、fallback を 31B → v1 (特化 SFT) に
    置き換える。「十分な精度が出たら v1 単独へ」の前段の立ち位置。
    """

    def test_default_fallback_is_builtin(self, db_path: Path) -> None:
        from src.tools.model_tiers import Tier, resolve_local_fallback_model

        assert resolve_local_fallback_model(Tier.NARRATIVE, db_path=db_path) == _N_SLOT
        assert resolve_local_fallback_model(Tier.FAST, db_path=db_path) == _S_SLOT

    def test_db_key_overrides_fallback(self, db_path: Path) -> None:
        from src.tools.model_tiers import Tier, resolve_local_fallback_model

        save_config(
            MODEL_TIERS_CONFIG_KEY, {"fallback:narrative": "kuebiko-sft:26b"}, db_path=db_path
        )
        invalidate_model_tiers_cache()
        assert resolve_local_fallback_model(Tier.NARRATIVE, db_path=db_path) == "kuebiko-sft:26b"
        # 他ティアは BUILTIN のまま
        assert resolve_local_fallback_model(Tier.REASONING, db_path=db_path) == _S_SLOT

    def test_external_primary_gets_configured_fallback_arm(self, db_path: Path) -> None:
        from src.tools.llm_fallback import FallbackLLMClient
        from src.tools.model_tiers import Step

        # narrative_think=off で ThinkOnClient wrapper を外し fallback 構造を直接検査する
        save_config(
            MODEL_TIERS_CONFIG_KEY,
            {
                "narrative": "claudecode:sonnet",
                "fallback:narrative": "kuebiko-sft:26b",
                "narrative_think": "off",
            },
            db_path=db_path,
        )
        invalidate_model_tiers_cache()
        llm = build_llm_for(Step.EVENT_NEWS, _cfg(), db_path=db_path)
        assert isinstance(_unwrap(llm), FallbackLLMClient)
        assert _unwrap(llm)._fallback.model == "kuebiko-sft:26b"  # noqa: SLF001

    def test_validation_rejects_external_fallback(self) -> None:
        # fallback は外部障害時の受け皿なので外部プロバイダは不可
        raw = dict(_BASE_TIERS, **{"fallback:narrative": "anthropic:claude-sonnet-5"})
        errs = validate_model_tiers(raw)
        assert any("fallback" in e for e in errs)

    def test_validation_rejects_unknown_tier_and_embedding(self) -> None:
        errs = validate_model_tiers(dict(_BASE_TIERS, **{"fallback:no_such": "gemma4:26b"}))
        assert any("no_such" in e for e in errs)
        errs = validate_model_tiers(dict(_BASE_TIERS, **{"fallback:embedding": "gemma4:26b"}))
        assert any("embedding" in e for e in errs)

    def test_validation_rejects_forbidden_model(self) -> None:
        errs = validate_model_tiers(dict(_BASE_TIERS, **{"fallback:narrative": "qwen2:7b"}))
        assert errs != []

    def test_empty_fallback_allowed(self) -> None:
        assert validate_model_tiers(dict(_BASE_TIERS, **{"fallback:narrative": ""})) == []


class TestMergePreservingStepOverrides:
    """UI のティア保存 (step キーなし) が既存 override を消さないこと。"""

    def test_tier_only_save_inherits_existing_overrides(self) -> None:
        from src.tools.model_tiers import merge_preserving_step_overrides

        doc = dict(_BASE_TIERS)
        current = {"step:triage": "kuebiko-sft:s1", "fallback:narrative": "kuebiko-sft:26b"}
        merged = merge_preserving_step_overrides(doc, current)
        assert merged["step:triage"] == "kuebiko-sft:s1"
        assert merged["fallback:narrative"] == "kuebiko-sft:26b"
        assert merged["fast"] == "gemma4:26b"
        assert doc == _BASE_TIERS  # 入力は変異させない

    def test_explicit_step_keys_take_full_control(self) -> None:
        from src.tools.model_tiers import merge_preserving_step_overrides

        doc = dict(_BASE_TIERS, **{"step:event_news": "kuebiko-sft:26b"})
        current = {"step:triage": "kuebiko-sft:s1", "fallback:narrative": "kuebiko-sft:26b"}
        merged = merge_preserving_step_overrides(doc, current)
        # doc が step キーを持つ = step 族は明示管理 (含めなかったものは削除の意思)。
        # fallback 族は doc に無いので現値を継承 (族ごとに独立判定)
        assert "step:triage" not in merged
        assert merged["step:event_news"] == "kuebiko-sft:26b"
        assert merged["fallback:narrative"] == "kuebiko-sft:26b"


class TestRetiredSteps:
    """退役した step の上書きは警告して読み捨てる (P0-05)。保存が詰まらないこと。"""

    _RETIRED = "step:alert_law_enforcement_judge"

    def test_retired_step_override_passes_validation(self) -> None:
        raw = dict(_BASE_TIERS, **{self._RETIRED: "kuebiko-sft:s23i"})
        assert validate_model_tiers(raw) == []

    def test_unknown_non_retired_step_still_rejected(self) -> None:
        raw = dict(_BASE_TIERS, **{"step:no_such_step": "gemma4:26b"})
        assert any("未知の step" in e for e in validate_model_tiers(raw))

    def test_retired_override_is_not_carried_over_on_merge(self) -> None:
        from src.tools.model_tiers import merge_preserving_step_overrides

        current = {self._RETIRED: "kuebiko-sft:s23i", "step:triage": "kuebiko-sft:s1"}
        merged = merge_preserving_step_overrides(dict(_BASE_TIERS), current)
        assert self._RETIRED not in merged
        assert merged["step:triage"] == "kuebiko-sft:s1"

    def test_retired_override_is_dropped_from_explicit_doc(self) -> None:
        from src.tools.model_tiers import merge_preserving_step_overrides

        doc = dict(_BASE_TIERS, **{self._RETIRED: "x", "step:triage": "kuebiko-sft:s1"})
        merged = merge_preserving_step_overrides(doc, {})
        assert self._RETIRED not in merged
        assert merged["step:triage"] == "kuebiko-sft:s1"

    def test_load_step_overrides_skips_retired(self, db_path: Path) -> None:
        save_config(
            MODEL_TIERS_CONFIG_KEY,
            {self._RETIRED: "kuebiko-sft:s23i", "step:triage": "kuebiko-sft:s1"},
            db_path=db_path,
        )
        invalidate_model_tiers_cache()
        assert load_step_overrides(db_path=db_path) == {"triage": "kuebiko-sft:s1"}

    def test_step_is_removed_from_registry(self) -> None:
        assert "alert_law_enforcement_judge" not in {s.value for s in Step}

    def test_resave_with_current_values_succeeds(self, db_path: Path) -> None:
        """版 45 相当 (退役済みの上書きを含む) を GET → 同じ値で POST しても検証が通る。"""
        from src.tools.model_tiers import merge_preserving_step_overrides

        save_config(
            MODEL_TIERS_CONFIG_KEY,
            dict(_BASE_TIERS, **{self._RETIRED: "kuebiko-sft:s23i"}),
            db_path=db_path,
        )
        invalidate_model_tiers_cache()
        current = {f"step:{k}": v for k, v in load_step_overrides(db_path=db_path).items()}
        doc = merge_preserving_step_overrides(dict(_BASE_TIERS), current)
        assert validate_model_tiers(doc) == []


_BASE_TIERS: dict[str, str] = {
    "reasoning": "gemma4:31b",
    "narrative": "gemma4:31b",
    "fast": "gemma4:26b",
    "dialog": "gemma4:26b",
    "embedding": "snowflake-arctic-embed2",
}
