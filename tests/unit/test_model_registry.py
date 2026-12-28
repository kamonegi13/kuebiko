"""P0-27: 登録簿。設定で割り当てたモデルは登録済みでなければならない。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from src.tools import model_registry as reg

_CURRENT = json.loads(
    (Path(__file__).parent.parent / "fixtures" / "model_tiers_current.json").read_text()
)
_EXTERNAL_PREFIXES = ("anthropic:", "claudecode:")
_EMBEDDING_TIER = "embedding"


def _assigned_models() -> set[str]:
    values: set[str] = set()
    for tier, model in _CURRENT["tiers"].items():
        if tier != _EMBEDDING_TIER:
            values.add(model)
    values.update(_CURRENT["step_overrides"].values())
    values.update(_CURRENT["local_fallbacks"].values())
    return {m for m in values if not m.startswith(_EXTERNAL_PREFIXES)}


@pytest.mark.parametrize("model", sorted(_assigned_models()))
def test_assigned_local_model_is_registered(model: str) -> None:
    assert reg.is_registered(model), f"{model} を model_registry に登録する (1 行)"


def test_unregistered_model_is_reported() -> None:
    assert reg.is_registered("kuebiko-sft:n20")  # 11-14 に登録 (翻訳・和訳)
    assert reg.is_registered("kuebiko-sft:n20rd")  # 11-15 に登録 (n20r + 翻訳規模の DPO)
    assert not reg.is_registered("kuebiko-sft:n21")
    assert not reg.is_registered("kuebiko-sft:s26")


def test_prefix_family_registration_covers_interpolation_tags() -> None:
    assert reg.is_registered("kuebiko-sft:s24ci65")
    assert reg.is_registered("kuebiko-sft:s25i65")


def test_resident_slot_models_are_registered() -> None:
    for model in reg.RESIDENT_SLOTS.values():
        assert reg.is_registered(model)


def test_longest_prefix_wins() -> None:
    cap = reg.find_capability("kuebiko-sft:s24c")
    assert cap is not None and cap.focus_v6 is True


def test_emergency_fallback_is_registered_and_not_resident_slot() -> None:
    for model in reg.EMERGENCY_FALLBACK_MODELS:
        assert reg.is_registered(model)
        assert model not in reg.RESIDENT_SLOTS.values()


def test_no_expired_model_exception() -> None:
    today = date.today()
    expired_models = [
        f"{model} ({until.isoformat()})"
        for model, until in reg.RESIDENT_EXCEPTIONS.items()
        if until < today
    ]
    expired_steps = [
        f"{step}={model} ({until.isoformat()})"
        for (step, model), until in reg.RESIDENT_STEP_EXCEPTIONS.items()
        if until < today
    ]
    assert not expired_models and not expired_steps, (
        f"期限切れのモデル例外が残っている: {expired_models + expired_steps}"
    )


def test_live_untrained_steps_are_listed_with_reason() -> None:
    """LM-11: S 枠の未学習 step はすべて KNOWN_UNTRAINED に理由つきで登録されている。"""
    from src.tools.model_tiers import STEP_REGISTRY, Tier
    from src.tools.task_prefix import prefix_for

    s_model = reg.RESIDENT_SLOTS["S"]
    missing: list[str] = []
    for step, spec in STEP_REGISTRY.items():
        if spec.tier in (Tier.FAST, Tier.REASONING) and not prefix_for(step, s_model):
            reason = reg.KNOWN_UNTRAINED.get(step.value, "").strip()
            if not reason:
                missing.append(step.value)
    assert not missing, f"KNOWN_UNTRAINED に未登録の未学習 step がある: {missing}"
