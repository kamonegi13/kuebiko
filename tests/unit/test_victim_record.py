"""被害組織ごとの記録の課題 (指示・描画・確かめ・印)。"""

from __future__ import annotations

import hashlib

import pytest

from src.cti.victim_record import (
    INSTRUCTION_PATH,
    INSTRUCTION_SHA256,
    Victim,
    VictimRecord,
    build_victim_record_prompt,
    check_record,
    render_victim_record_input,
    same_name,
    victim_record_instruction,
)
from src.tools.model_tiers import STEP_REGISTRY, Step, Tier
from src.tools.task_prefix import STEP_TRAINED_ONLY_FAMILIES, prefix_for, with_task_prefix

MARKER = "[task: victim_record]\n"
S27 = "kuebiko-sft:s27"
PRODUCTION_MODELS = (
    "kuebiko-sft:s26r",
    "kuebiko-sft:s26",
    "kuebiko-sft:s24ci65",
    "kuebiko-sft:n20rd",
    "gemma4:26b",
)


def _victim(name: str, **kw: object) -> Victim:
    base: dict[str, object] = {
        "name": name,
        "role": "subject",
        "impact": "data_exposure",
        "confirmation": "confirmed",
        "count_expr": None,
        "count_scope": "none",
        "size": "unknown",
    }
    base.update(kw)
    return Victim.model_validate(base)


def _record(*victims: Victim) -> VictimRecord:
    return VictimRecord(victims=list(victims), reason="r")


def test_instruction_is_frozen_version() -> None:
    assert hashlib.sha256(INSTRUCTION_PATH.read_bytes()).hexdigest() == INSTRUCTION_SHA256
    assert victim_record_instruction().startswith("あなたは CTI アナリストで")


def test_render_input_is_byte_stable() -> None:
    out = render_victim_record_input("題", "媒体", "2026-11-14T09:22:18+00:00", "本文")
    assert out == "## 記事\n見出し: 題\n媒体: 媒体\n日付: 2026-11-14\n本文:\n本文"


def test_render_input_truncates_body_to_12000() -> None:
    out = render_victim_record_input("t", "f", "2026-01-01", "あ" * 13000)
    assert out.endswith("あ" * 12000)
    assert "あ" * 12001 not in out


def test_prompt_is_instruction_then_input() -> None:
    prompt = build_victim_record_prompt("題", "媒体", "2026-11-14", "本文")
    assert prompt == victim_record_instruction() + "\n\n" + render_victim_record_input(
        "題", "媒体", "2026-11-14", "本文"
    )


def test_step_registered_in_fast_tier() -> None:
    assert STEP_REGISTRY[Step.VICTIM_RECORD].tier == Tier.FAST


def test_same_name_uses_head_before_parenthesis() -> None:
    assert same_name("A社 (Acme)", "A社")
    assert not same_name("A社", "B社")


def test_check_passes_clean_record() -> None:
    rec = _record(_victim("Acme", count_expr="約 1 万 4,000 件", count_scope="own"))
    assert check_record(rec, "Acme が漏えい", "Acme は約 1 万 4,000 件の漏えいを公表") == []


def test_check_flags_missing_name_but_not_unnamed_form() -> None:
    rec = _record(_victim("Ghost"), _victim("米国の銀行", role="other"))
    kinds = [(v.kind, v.name) for v in check_record(rec, "題", "本文")]
    assert kinds == [("name_missing", "Ghost")]


def test_check_flags_count_not_verbatim() -> None:
    rec = _record(_victim("Acme", count_expr="5万件", count_scope="own"))
    v = check_record(rec, "Acme", "Acme は 3 万件")
    assert [x.kind for x in v] == ["count_missing"]


def test_check_flags_inconsistent_subject_only() -> None:
    bad = _victim("Acme", confirmation="not_applicable")
    other = _victim("Acme", role="other", confirmation="not_applicable")
    assert [x.kind for x in check_record(_record(bad), "Acme", "")] == ["subject_inconsistent"]
    assert check_record(_record(other), "Acme", "") == []


@pytest.mark.parametrize("model", [None, *PRODUCTION_MODELS])
def test_production_models_get_no_marker(model: str | None) -> None:
    assert prefix_for(Step.VICTIM_RECORD, model) == ""
    if model:
        assert with_task_prefix("Q", Step.VICTIM_RECORD, model) == "Q"


def test_marker_only_for_registered_s27(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SFT_TASK_PREFIX_MODELS", raising=False)
    assert STEP_TRAINED_ONLY_FAMILIES[Step.VICTIM_RECORD] == (S27,)
    assert prefix_for(Step.VICTIM_RECORD, S27) == ""  # 登録簿へ足すまで今と同一
    monkeypatch.setenv("SFT_TASK_PREFIX_MODELS", S27)
    assert prefix_for(Step.VICTIM_RECORD, S27) == MARKER
    assert with_task_prefix("Q", Step.VICTIM_RECORD, S27) == MARKER + "Q"
    assert prefix_for(Step.VICTIM_RECORD, "kuebiko-sft:s26r") == ""
