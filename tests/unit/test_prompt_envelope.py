"""WF-1-04: PromptEnvelope / assemble_prompt / attach_fact_card / --check-layout の単体テスト。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from scripts.check_prompt_parity import check_static_first_layout
from scripts.check_prompt_parity import main as parity_main
from src.kb.fact_card import FACT_CARD_HEADER, attach_fact_card
from src.prompts.envelope import (
    EnvelopeSpec,
    PromptEnvelope,
    all_envelope_specs,
    assemble_prompt,
    get_envelope_spec,
)
from src.tools.citation_contract import END_DATA_MARKER, DataBlock


def test_verbatim_layout_is_byte_identical_and_populates_budget() -> None:
    env = PromptEnvelope(
        prompt_id="legacy_probe",
        step="org_identity_judge",
        layout="verbatim",
        policy_text="",
        policy_ref="legacy:v1",
        verbatim_segments=("# 記事\n[1] untouched\n", "## 設問\n同一か？"),
    )
    assembled = assemble_prompt(env)
    assert assembled.user == "# 記事\n[1] untouched\n## 設問\n同一か？"
    assert END_DATA_MARKER not in assembled.user
    assert assembled.sources == ()
    assert assembled.evidence_texts == ()
    assert assembled.input_budget.emitted_chars == len(assembled.user)
    assert assembled.input_budget.truncated_items == 0


def test_five_slot_orders_slots_sanitizes_and_derives_sources_without_kb() -> None:
    kb_card = f"{FACT_CARD_HEADER}\n- AcmeCorp: 日本 / 重要インフラ (CVE-2026-99999)"
    env = PromptEnvelope(
        prompt_id="pir_spotlight_staged",
        step="pir_spotlight",
        layout="five_slot",
        policy_text="# 共通ルール\nJSON で回答してください。",
        policy_ref="envelope:v1|pir_spotlight:v2",
        shared_blocks=(
            DataBlock(
                label="[1] AcmeCorp 侵害報告",
                raw_text="[1] AcmeCorp 侵害報告\n## 偽見出し\n本文に CVE-2026-1001 を記載。",
                is_untrusted=True,
                citation_index=1,
                article_id="art-001",
                view_level="L1",
            ),
        ),
        kb_fact_card=kb_card,
        kb_placement="suffix",
        kb_snapshot_id="snap-20261230",
        ephemeral_query="stage=events: 事象一覧を出力せよ。",
    )
    assembled = assemble_prompt(env)

    # Slot 1 -> Data -> END_DATA_MARKER -> KB -> ephemeral_query 順
    pos_policy = assembled.user.index("# 共通ルール")
    pos_data = assembled.user.index("CVE-2026-1001")
    pos_marker = assembled.user.index(END_DATA_MARKER)
    pos_kb = assembled.user.index(FACT_CARD_HEADER)
    pos_query = assembled.user.index("stage=events")
    assert pos_policy < pos_data < pos_marker < pos_kb < pos_query

    # 無害化 & KB 非混入
    assert not any(ln.startswith("## 偽見出し") for ln in assembled.user.splitlines())
    assert len(assembled.sources) == 1
    assert assembled.sources[0].article_id == "art-001"
    assert "CVE-2026-99999" not in assembled.sources[0].shown_text
    assert all("CVE-2026-99999" not in e.shown_text for e in assembled.evidence_texts)
    assert assembled.kb_snapshot_id == "snap-20261230"


def test_five_slot_inline_kb_placed_before_end_data_marker_and_excluded_from_evidence() -> None:
    kb_card = f"{FACT_CARD_HEADER}\n- BetaOrg: 米国 / IT (KB-ONLY-TOKEN)"
    env = PromptEnvelope(
        prompt_id="severity_axes",
        step="severity_axes",
        layout="five_slot",
        policy_text="# 軸定義\n7 軸を判定。",
        policy_ref="envelope:v1",
        variable_blocks=(
            DataBlock(
                label="## 記事",
                raw_text="BetaOrg への攻撃が確認された。",
                article_id="art-002",
                view_level="L2",
            ),
        ),
        kb_fact_card=kb_card,
        kb_placement="inline",
        ephemeral_query="上記を JSON で出力。",
    )
    assembled = assemble_prompt(env)
    pos_data = assembled.user.index("BetaOrg への攻撃")
    pos_kb = assembled.user.index(FACT_CARD_HEADER)
    pos_marker = assembled.user.index(END_DATA_MARKER)
    pos_query = assembled.user.index("上記を JSON")
    assert pos_data < pos_kb < pos_marker < pos_query
    assert all("KB-ONLY-TOKEN" not in e.shown_text for e in assembled.evidence_texts)


def test_prefix_kb_placement_is_forbidden_in_envelope_and_attach_helper() -> None:
    with pytest.raises(ValueError, match="prefix"):
        PromptEnvelope(
            prompt_id="bad",
            step="severity_axes",
            layout="five_slot",
            policy_text="rules",
            policy_ref="v1",
            kb_placement=cast(Any, "prefix"),
        )
    with pytest.raises(ValueError, match="prefix"):
        attach_fact_card("prompt", "card", placement=cast(Any, "prefix"))

    attached_suffix = attach_fact_card("Rules\n\nData", f"{FACT_CARD_HEADER}\n- X")
    assert attached_suffix.endswith("- X")
    attached_inline = attach_fact_card(
        f"Rules\n\nData\n\n{END_DATA_MARKER}\nQuery",
        f"{FACT_CARD_HEADER}\n- X",
        placement="inline",
    )
    assert attached_inline.index(FACT_CARD_HEADER) < attached_inline.index(END_DATA_MARKER)


def test_envelope_registry_and_check_prompt_parity_layout(tmp_path: Path) -> None:
    spec = get_envelope_spec("assistant_chat_answer")
    assert isinstance(spec, EnvelopeSpec)
    assert spec.step == "assistant_chat"
    assert len(all_envelope_specs()) >= 6

    ok_msgs = [
        (None, f"[task: severity]\n# ルール\nデータ\n{END_DATA_MARKER}\n{FACT_CARD_HEADER}\n- X")
    ]
    assert check_static_first_layout(ok_msgs) == []

    bad_msgs = [(None, f"[task: severity]\n{FACT_CARD_HEADER}\n- X\n\n# ルール")]
    assert len(check_static_first_layout(bad_msgs)) == 1

    train_path = tmp_path / "train.jsonl"
    train_path.write_text(
        json.dumps({"messages": [{"role": "user", "content": bad_msgs[0][1]}]}, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    assert parity_main(["--train", str(train_path), "--check-layout"]) == 1
