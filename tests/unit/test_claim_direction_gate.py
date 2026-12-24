"""見立ての向きの関門 (claim_guard.apply_direction_gate)。LLM は mock、判定は決定論。"""

from __future__ import annotations

import hashlib
from typing import Any
from unittest.mock import AsyncMock

import pytest

from src.assessment import claim_guard
from src.assessment.claim_guard import (
    DIRECTION_GATE_ENV,
    SUBJECT_GATE_ENV,
    apply_direction_gate,
    direction_conflict,
    direction_gate_mode,
    direction_hint,
    guard_claim,
)
from src.assessment.situation_store import RevisionRow
from src.synthesis.grounded.estimate import HypothesisScore, KeyJudgment
from src.synthesis.grounded.hypotheses import get_hypothesis
from src.synthesis.grounded.passes import _render

QUESTION = "日本の重要インフラに対する諜報・情報窃取は悪化しているか"
PREV_CLAIM = "日本の重要インフラに対する諜報・情報窃取は横ばいで推移している。"
DENY = "日本の重要インフラに対する諜報・情報窃取が悪化していると判断する直接的な証拠は乏しい。"
GOOD = "日本の重要インフラに対する諜報・情報窃取は、攻撃の継続が重なり悪化の傾向にあると判断する。"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SUBJECT_GATE_ENV, "on")
    monkeypatch.delenv(DIRECTION_GATE_ENV, raising=False)


def _prev() -> RevisionRow:
    return RevisionRow(
        situation_id="s-1",
        rev=3,
        claim=PREV_CLAIM,
        claim_type="structural",
        leading_hypothesis="trend_flat",
        confidence="moderate",
        confidence_basis="",
        hypotheses_json="[]",
        assumptions_json="[]",
        missing_json="[]",
        indicators_json="[]",
        implication="",
        delta_type="no_change",
        delta_note="",
        created_at="2026-10-01T00:00:00+00:00",
    )


def _j(claim: str, leading: str = "trend_worsening") -> KeyJudgment:
    return KeyJudgment(
        id="s-1",
        claim=claim,
        domain="cyber_incident",
        leading_hypothesis=leading,
        confidence="moderate",
        confidence_basis="",
        hypotheses=(
            HypothesisScore(hypothesis=leading, consistent=3, inconsistent=0, verdict="leading"),
        ),
        evidence=(),
    )


def _llm(*claims: str) -> Any:
    llm = AsyncMock()
    llm.generate_structured.side_effect = [claim_guard._WireClaim(claim=c) for c in claims]
    return llm


async def _gate(llm: Any, j: KeyJudgment, *, flip: bool = True) -> tuple[KeyJudgment, str]:
    return await apply_direction_gate(
        llm=llm, j=j, prev=_prev(), question=QUESTION, title="T", flip_confirmed=flip
    )


def test_directions_reference_existing_hypotheses() -> None:
    for hid in (*claim_guard._DIRECTIONS, *claim_guard._NULL_DIRECTIONS):
        assert get_hypothesis(hid) is not None


@pytest.mark.parametrize(
    "claim",
    [
        "日本国内の重要インフラに対する諜報・情報窃取の悪化を示す直接的な確認事案は今期も観測されておらず、判定は前回据え置きである。",
        DENY,
        "日本の重要インフラに対する破壊・妨害の悪化を示す新着証拠はなく、判定は据え置く",
    ],
)
def test_worsening_denial_conflicts(claim: str) -> None:
    assert direction_conflict("trend_worsening", claim)


@pytest.mark.parametrize(
    "claim",
    [
        GOOD,
        "ランサムウェア被害は継続的に観測されており、悪化傾向にある。",
        "悪化の傾向にあるが、日本国内の直接証拠は観測されていない。",
    ],
)
def test_worsening_affirmation_does_not_conflict(claim: str) -> None:
    assert direction_conflict("trend_worsening", claim) == ""


def test_crossed_and_improving_directions() -> None:
    assert direction_conflict("threshold_crossed", "活動は平時の水準にとどまり、判定は据え置く。")
    assert not direction_conflict("threshold_crossed", "活動は平時の水準を遥かに超えた段階にある。")
    assert direction_conflict("trend_improving", "改善を示す証拠は観測されていない。")
    assert not direction_conflict("trend_improving", "対処の普及で改善の傾向にある。")


@pytest.mark.parametrize("hid", ["trend_observation_change", "unknown_id"])
def test_non_assertive_hypotheses_are_out_of_scope(hid: str) -> None:
    assert direction_conflict(hid, DENY) == ""
    assert direction_hint(hid) == ""


def test_mode_defaults_to_shadow_and_rejects_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    assert direction_gate_mode() == "shadow"
    monkeypatch.setenv(DIRECTION_GATE_ENV, "bogus")
    assert direction_gate_mode() == "shadow"
    monkeypatch.setenv(DIRECTION_GATE_ENV, "1")
    assert direction_gate_mode() == "shadow"
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    assert direction_gate_mode() == "on"


@pytest.mark.asyncio
async def test_shadow_keeps_claim_and_notes() -> None:
    llm = _llm(GOOD)
    j, note = await _gate(llm, _j(DENY))
    assert j.claim == DENY
    assert "記録のみ" in note
    llm.generate_structured.assert_not_awaited()


@pytest.mark.asyncio
async def test_off_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DIRECTION_GATE_ENV, "off")
    j, note = await _gate(_llm(), _j(DENY))
    assert (j.claim, note) == (DENY, "")


@pytest.mark.asyncio
async def test_non_flip_on_rewrites_with_dedicated_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    llm = _llm(GOOD)
    j, note = await _gate(llm, _j(DENY), flip=False)
    assert j.claim == GOOD
    assert "書き直し" in note
    prompt = llm.generate_structured.await_args.args[0]
    assert "変わっていませんが" in prompt  # 固着用プロンプト (反転用ではない)


@pytest.mark.asyncio
async def test_non_flip_on_holds_previous_when_still_conflicting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    j, note = await _gate(_llm("悪化を示す証拠は観測されていない。"), _j(DENY), flip=False)
    assert j.claim == PREV_CLAIM
    assert "前回を保持" in note


@pytest.mark.asyncio
async def test_non_flip_shadow_logs_once_per_day_per_situation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claim_guard._logged_stuck.clear()
    calls: list[str] = []
    monkeypatch.setattr(claim_guard._log, "warning", lambda event, **kw: calls.append(event))
    for _ in range(3):
        j, note = await _gate(_llm(), _j(DENY), flip=False)
        assert (j.claim, note) == (DENY, "")
    assert calls.count("claim_direction_gate_nonflip") == 1
    claim_guard._logged_stuck["s-1"] = "2000-01-01"  # 日付が変われば再び出す
    await _gate(_llm(), _j(DENY), flip=False)
    assert calls.count("claim_direction_gate_nonflip") == 2


@pytest.mark.parametrize(
    ("hid", "claim"),
    [
        ("trend_flat", "悪化傾向は維持されているが、悪化を示す証拠は追加されていない。"),
        ("trend_flat", "日本の重要インフラに対する諜報・情報窃取は悪化している"),
        ("threshold_within_normal", "活動の段階が上がった。"),
    ],
)
def test_null_view_contradicted_by_change_claim(hid: str, claim: str) -> None:
    assert direction_conflict(hid, claim)


@pytest.mark.parametrize(
    ("hid", "claim"),
    [
        ("trend_flat", "構成比は横ばいで、悪化の傾向にあるとは言えない。"),
        ("trend_flat", "悪化していると判断する直接的な証拠は乏しい。"),
        ("threshold_within_normal", "観測は限定的で平時の水準内にある。"),
        ("threshold_within_normal", "平時の水準を越えたと判断する直接証拠は乏しい。"),
    ],
)
def test_null_view_consistent_claim_does_not_conflict(hid: str, claim: str) -> None:
    assert direction_conflict(hid, claim) == ""


@pytest.mark.asyncio
async def test_on_retries_once_with_direction_and_adopts_consistent_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    llm = _llm(GOOD)
    j, note = await _gate(llm, _j(DENY))
    assert j.claim == GOOD
    assert "書き直し" in note
    assert llm.generate_structured.await_count == 1
    assert "新しい見立ての向き" in llm.generate_structured.await_args.args[0]


@pytest.mark.asyncio
async def test_on_holds_previous_claim_when_retry_still_conflicts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    llm = _llm("悪化を示す証拠は観測されていない。")
    j, note = await _gate(llm, _j(DENY))
    assert j.claim == PREV_CLAIM
    assert "前回を保持" in note
    assert llm.generate_structured.await_count == 1


@pytest.mark.asyncio
async def test_on_holds_previous_claim_when_retry_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    llm = AsyncMock()
    llm.generate_structured.side_effect = RuntimeError("boom")
    j, _ = await _gate(llm, _j(DENY))
    assert j.claim == PREV_CLAIM


@pytest.mark.asyncio
async def test_consistent_claim_passes_without_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    llm = _llm()
    j, note = await _gate(llm, _j(GOOD))
    assert (j.claim, note) == (GOOD, "")
    llm.generate_structured.assert_not_awaited()


@pytest.mark.asyncio
async def test_guard_claim_applies_direction_gate_after_incremental_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    llm = _llm(GOOD)
    res = await guard_claim(
        llm=llm, j=_j(DENY), prev=_prev(), question=QUESTION, title="T", flip_confirmed=True
    )
    assert res.judgment.claim == GOOD
    assert any("向き" in n for n in res.notes)


def test_rewrite_prompt_is_unchanged_when_direction_hint_is_empty() -> None:
    """旗 off (direction_hint 空) のプロンプトは従来と同一 (運用者ペルソナ前置きを除く本体)。"""
    text = _render(
        "synthesis/claim_rewrite.j2",
        situation_title="T",
        question="Q",
        prev_label="a",
        new_label="b",
        direction_hint="",
        confidence="high",
        prev_claim="c",
        evidence=["e1"],
    )
    body = text[text.index("継続追跡") :]
    assert (
        hashlib.sha256(body.encode()).hexdigest()
        == "7785348d98c75b899b5ee3c5f83bb677ebeae5eec5a045402ec71e7c3f22ccc7"
    )


@pytest.mark.asyncio
async def test_stuck_rewrite_prompt_carries_confidence_and_whole_supporting_excerpts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """固着の書き直しにも確度と supports の抜粋を渡す (抜粋は字数で切らない、4 件まで)。"""
    from dataclasses import replace

    from src.synthesis.grounded.estimate import EvidenceItem

    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    long_excerpt = "長い引用" * 60  # 240 字 (反転の書き直しの上限 120 字を越える)
    evidence = (
        EvidenceItem("a1", "unknown", "unattributed", long_excerpt, "supports"),
        EvidenceItem("a2", "unknown", "unattributed", "反証の抜粋", "contradicts"),
        *(
            EvidenceItem(f"b{i}", "unknown", "unattributed", f"支持{i}", "supports")
            for i in range(5)
        ),
    )
    llm = _llm(GOOD)
    j, _ = await _gate(llm, replace(_j(DENY), evidence=evidence), flip=False)
    assert j.claim == GOOD
    prompt = llm.generate_structured.await_args.args[0]
    assert "(確度: moderate)" in prompt
    assert f"「{long_excerpt}」" in prompt
    assert "反証の抜粋" not in prompt
    assert "支持2" in prompt and "支持3" not in prompt


def _long_evidence_judgment() -> KeyJudgment:
    from dataclasses import replace

    from src.synthesis.grounded.estimate import EvidenceItem

    long_excerpt = "長い引用" * 60
    ev = (EvidenceItem("a1", "unknown", "unattributed", long_excerpt, "supports"),)
    return replace(_j(DENY), evidence=ev)


def test_flip_rewrite_with_direction_keeps_whole_excerpt_and_shape_rule() -> None:
    """旗 on の反転の書き直しは抜粋を切らず、claim の形 (短い 1 文・事例を列挙しない) を渡す。"""
    j = _long_evidence_judgment()
    on = claim_guard._render_prompt(j, _prev(), "T", QUESTION, with_direction=True)
    off = claim_guard._render_prompt(j, _prev(), "T", QUESTION, with_direction=False)
    whole = j.evidence[0].excerpt
    assert f"「{whole}」" in on
    assert "事例を列挙しない" in on and "直接/間接の別" in on
    assert "主語の事例として書かない" in on
    assert f"「{whole[:120]}」" in off
    assert "事例を列挙しない" not in off and "主語の事例として書かない" not in off


@pytest.mark.asyncio
async def test_stuck_rewrite_prompt_carries_shape_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    llm = _llm(GOOD)
    await _gate(llm, _long_evidence_judgment(), flip=False)
    prompt = llm.generate_structured.await_args.args[0]
    assert "事例を列挙しない" in prompt and "主語の事例として書かない" in prompt


@pytest.mark.asyncio
async def test_evidence_rule_is_omitted_when_no_excerpt(monkeypatch: pytest.MonkeyPatch) -> None:
    """抜粋が 0 件なら証拠の扱いの節を出さない (形の規則は残す)。"""
    monkeypatch.setenv(DIRECTION_GATE_ENV, "on")
    llm = _llm(GOOD)
    await _gate(llm, _j(DENY), flip=False)
    prompt = llm.generate_structured.await_args.args[0]
    assert "事例を列挙しない" in prompt
    assert "証拠の扱い" not in prompt
    on = claim_guard._render_prompt(_j(DENY), _prev(), "T", QUESTION, with_direction=True)
    assert "証拠の扱い" not in on


def test_detects_worsening_denied_as_evidence_of_worsening() -> None:
    """出力監査 11-28 P15: 「悪化していることを示す…証拠は乏しく…据え置く」は悪化と食い違う。"""
    from src.assessment.claim_guard import direction_conflict

    claim = (
        "日本の重要インフラに対する諜報・情報窃取が悪化していることを示す直接的な証拠は乏しく、"
        "判定は低確度のまま据え置く。"
    )
    assert direction_conflict("trend_worsening", claim) != ""
    hedged = "脅威は強まっている可能性があるが、日本の組織を標的とする直接の証拠は乏しい。"
    assert direction_conflict("trend_worsening", hedged) == ""


def test_supporting_excerpts_fall_back_to_contradicts_then_neutral() -> None:
    """supports が 0 件のときは contradicts → neutral の順にフォールバックする。"""
    from dataclasses import replace

    from src.synthesis.grounded.estimate import EvidenceItem

    only_contra = replace(
        _j(GOOD),
        evidence=(
            EvidenceItem("a1", "unknown", "unattributed", "中立の抜粋", "neutral"),
            EvidenceItem("a2", "unknown", "unattributed", "反証の抜粋", "contradicts"),
        ),
    )
    assert claim_guard._supporting_excerpts(only_contra) == ["反証の抜粋"]  # noqa: SLF001

    only_neutral = replace(
        _j(GOOD),
        evidence=(EvidenceItem("a1", "unknown", "unattributed", "中立の抜粋", "neutral"),),
    )
    assert claim_guard._supporting_excerpts(only_neutral) == ["中立の抜粋"]  # noqa: SLF001


def test_rewrite_prompts_guard_empty_evidence() -> None:
    """証拠の抜粋が本当に空のときは未記載の帰属・動機を足さない注記を出す。"""
    on = claim_guard._render_prompt(_j(DENY), _prev(), "T", QUESTION, with_direction=True)  # noqa: SLF001
    assert "証拠の抜粋なし" in on
    stuck = _render(
        "synthesis/claim_direction_rewrite.j2",
        situation_title="T",
        question=QUESTION,
        label="b",
        direction_hint="h",
        confidence="low",
        current_claim="c",
        evidence=[],
    )
    assert "証拠の抜粋なし" in stuck
