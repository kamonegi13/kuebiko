"""P1-09: src/prompts/v2_compiler.py と 48-spec 0 漏れ・Compact Slot 4 の単体テスト。"""

from __future__ import annotations

import pytest

from src.prompts.builder import build_envelope, register_all_envelope_specs
from src.prompts.envelope import assemble_prompt, envelope_prompt_config_keys
from src.prompts.policies_v2 import SLOT4_REMINDERS, STATIC_FIVE_SLOT_SPECS
from src.prompts.rubric_model import RubricSection, SummarizerRubric
from src.prompts.v2_compiler import (
    REQUIRED_BLOCK_LABELS_BY_PROMPT,
    compile_all_v2_policies,
    compile_v1_rubric_to_v2_policy,
    sanitize_compiled_policy,
)
from src.prompts.v2_policy import DB_ENVELOPE_SPECS, LEGACY_SYNTHESIS_RUBRIC_KEYS
from src.storage.config_schema_v2 import ENVELOPE_PROMPT_CONFIG_KEYS


def test_all_48_specs_zero_jinja_and_db_keys_aligned() -> None:
    """全 48 EnvelopeSpec と全 22 five_slot ポリシーが {{}}/{%/単独変数 0 漏れを満たす。"""
    specs = register_all_envelope_specs()
    assert len(specs) == 48
    assert len(DB_ENVELOPE_SPECS) == 14
    assert len(STATIC_FIVE_SLOT_SPECS) == 8

    # ioc_llm_verifier は実 PG キー ioc_llm_verifier_rubric に統一
    assert specs["ioc_llm_verifier"].policy_config_key == "ioc_llm_verifier_rubric"
    # pir_llm_judge は DB 未存在キーを持たない静的 five_slot
    assert specs["pir_llm_judge"].policy_config_key is None
    assert specs["pir_llm_judge"].layout == "five_slot"

    # 全 DB 登録キー + 旧 synthesis キーが ENVELOPE_PROMPT_CONFIG_KEYS に包含される
    registered_keys = envelope_prompt_config_keys()
    assert "ioc_verify_rubric" not in registered_keys
    assert "pir_llm_judge_rubric" not in registered_keys
    assert registered_keys <= ENVELOPE_PROMPT_CONFIG_KEYS
    for legacy_key in LEGACY_SYNTHESIS_RUBRIC_KEYS:
        assert legacy_key in ENVELOPE_PROMPT_CONFIG_KEYS

    compiled = compile_all_v2_policies(summarizer_variant="b1_v8r8")
    five_slot_ids = {pid for pid, s in specs.items() if s.layout == "five_slot"}
    assert set(compiled) == five_slot_ids
    assert len(compiled) == 22

    for pid, pol in compiled.items():
        assert len(pol.policy_sha) == 16
        for forbidden in ("{{", "}}", "{%", "{#"):
            assert forbidden not in pol.policy_text, f"{pid} leaked {forbidden}"
        # 再検査でも例外なし
        sanitize_compiled_policy(pid, pol.policy_text)


def test_sanitize_compiled_policy_allows_json_and_enums_but_rejects_vars() -> None:
    ok_text = (
        'ルール: importance は {high, medium, low}。出力例: {"editorial_stance": "factual_report"}'
    )
    assert sanitize_compiled_policy("triage", ok_text) == ok_text

    for bad in (
        "short",
        "これは十分に長いテキストですが {{ title }} が残っています。",
        "これは十分に長いテキストですが {% if x %} が残っています。",
        "これは十分に長いテキストですが {candidates} が残っています。",
    ):
        with pytest.raises(ValueError):
            sanitize_compiled_policy("triage", bad)


def test_summarizer_b1_drops_editorial_stance_and_b2_compacts_importance() -> None:
    b1 = compile_all_v2_policies(summarizer_variant="b1_v8r8")["summarizer"]
    b2 = compile_all_v2_policies(summarizer_variant="b2_compact")["summarizer"]
    assert "`editorial_stance`:" not in b1.policy_text
    assert "`editorial_stance`:" not in b2.policy_text
    assert len(b2.policy_text) < len(b1.policy_text)


def test_judgment_candidates_rewrite_and_required_labels() -> None:
    rubric = SummarizerRubric(
        sections=[
            RubricSection(
                field_id="actors",
                body="候補 (記事に登場した既知アクター): {candidates}\nルールに従って出力する。",
            )
        ]
    )
    pol = compile_v1_rubric_to_v2_policy(
        "judgment_classifier",
        rubric,
        rewrites=("judgment_candidates_ref",),
    )
    assert "{candidates}" not in pol.policy_text
    assert "候補アクター" in pol.policy_text
    assert pol.required_block_labels == REQUIRED_BLOCK_LABELS_BY_PROMPT["judgment_classifier"]


def test_compact_slot4_and_severity_axes_no_published_line() -> None:
    assert len(SLOT4_REMINDERS["severity_axes"]) <= 95
    assert len(SLOT4_REMINDERS["judgment_classifier"]) <= 80
    assert len(SLOT4_REMINDERS["pir_llm_judge"]) <= 70

    env = build_envelope(
        "severity_axes",
        {"article_id": "a1", "title": "侵害報道", "published": "2026-12-30", "body": "本文"},
        as_of="2026-12-30",
        release_id="v2",
    )
    assembled = assemble_prompt(env)
    assert "公開日:" not in assembled.user
    assert "見出し: 侵害報道" in assembled.user
    assert "『分からないとき』の値" in assembled.user
