"""WF-3-00a: 非 DB 維持・fallback プロンプト群の layout='verbatim' バイト一致テスト。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.eventnews.generator import (
    _PROMPT_TEMPLATE_V7,
    _PROMPT_TEMPLATE_V8,
    _numbered_members,
    _prompt_env,
    build_prompt,
)
from src.eventnews.models import MemberArticle
from src.prompts.envelope import (
    all_envelope_specs,
    envelope_prompt_config_keys,
    get_envelope_spec,
)
from src.prompts.verbatim_registry import (
    NON_DB_VERBATIM_SPECS,
    VERBATIM_TEMPLATE_PROMPT_IDS,
    register_non_db_verbatim_specs,
    verbatim_prompt_id_for_template,
    wrap_verbatim,
)


def test_all_20_non_db_verbatim_specs_registered_and_non_db() -> None:
    register_non_db_verbatim_specs()
    assert len(NON_DB_VERBATIM_SPECS) == 20
    for spec in NON_DB_VERBATIM_SPECS:
        got = get_envelope_spec(spec.prompt_id)
        assert got == spec
        assert got.layout == "verbatim"
        assert got.policy_config_key is None
    # Non-DB verbatim specs must never pollute ENVELOPE_PROMPT_CONFIG_KEYS (R-2)
    keys = envelope_prompt_config_keys()
    for spec in NON_DB_VERBATIM_SPECS:
        assert spec.prompt_id not in keys
    assert len(all_envelope_specs()) >= 26  # 6 Wave 0b + 20 non-DB verbatim


@pytest.mark.parametrize(
    "spec", NON_DB_VERBATIM_SPECS, ids=[s.prompt_id for s in NON_DB_VERBATIM_SPECS]
)
def test_wrap_verbatim_is_byte_identical_for_all_20_prompt_ids(spec: object) -> None:
    from src.prompts.envelope import EnvelopeSpec

    assert isinstance(spec, EnvelopeSpec)
    raw = (
        "先頭空白と改行、特殊記号 [1] ## <!-- END_DATA --> <start_of_turn> を含む\n"
        f"テスト本文 for {spec.prompt_id}\n\n"
    )
    sys_msg = "System prompt with exact bytes\n"
    assembled = wrap_verbatim(spec.prompt_id, raw, system_text=sys_msg)
    assert assembled.user == raw
    assert assembled.user.encode("utf-8") == raw.encode("utf-8")
    assert assembled.system == sys_msg
    assert assembled.step == spec.step
    assert assembled.input_budget.emitted_chars == len(raw)
    assert assembled.input_budget.truncated_items == 0
    assert assembled.sources == ()
    assert assembled.evidence_texts == ()


def test_wrap_verbatim_rejects_unknown_and_non_verbatim_prompt_id() -> None:
    with pytest.raises(KeyError):
        wrap_verbatim("no_such_prompt_id", "hello")
    with pytest.raises(ValueError, match="expected 'verbatim'"):
        wrap_verbatim("pir_compile", "hello")


@pytest.mark.parametrize(
    "tmpl_name",
    [_PROMPT_TEMPLATE_V7, _PROMPT_TEMPLATE_V8],
)
def test_eventnews_v7_v8_build_prompt_byte_identical_via_verbatim(tmpl_name: str) -> None:
    member = MemberArticle(
        article_id="a1",
        title="Sample Incident",
        url="https://example.invalid/a1",
        feed_title="FeedA",
        feed_url="https://example.invalid/feed",
        host="example.invalid",
        importance="high",
        category="incident",
        status="posted",
        anchor_ts=datetime(2026, 12, 30, 0, 0, tzinfo=UTC),
        summary="summary text",
        body="body text with CVE-2026-1234",
        entities=frozenset({("cve", "CVE-2026-1234")}),
    )
    via_build = build_prompt(
        [member],
        "CVE-2026-1234",
        template=tmpl_name,
        preselected=True,
        omitted_count=0,
    )
    direct = (
        _prompt_env()
        .get_template(tmpl_name)
        .render(
            members=_numbered_members([member]),
            omitted=0,
            solo=True,
            rewrite_hint="",
            allowed_identifiers_text="CVE-2026-1234",
        )
    )
    assert via_build == direct
    assert verbatim_prompt_id_for_template(tmpl_name) in {
        "event_news_refine_v7",
        "event_news_refine_v8",
    }


def test_all_six_verbatim_templates_mapped() -> None:
    assert set(VERBATIM_TEMPLATE_PROMPT_IDS.values()) == {
        "event_news_refine_v7",
        "event_news_refine_v8",
        "detect_ml_select",
        "claim_rewrite",
        "claim_direction_rewrite",
        "render_v9",
    }
