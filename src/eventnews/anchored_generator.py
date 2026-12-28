"""eventnews-v7 (anchor つき) の生成と関門 (n20 T5、旗 ``FACT_ANCHOR``)。

- on: ``generator.generate_draft`` がここへ委ねる。v7 で生成 → anchor の関門 → (留保語の脱落が
  あれば 1 回だけ作り直し) → 違反の行を落とし anchor を捨てた ``EventNewsDraft`` を返す。
  以降 (識別子関門・転載の関門・版の記録) は v6 と同じ経路。全行が落ちたら ``LLMError``
  (runner が「版を書かない」に倒す — 空の本文は出せない)。
- shadow: 本番 (v6) の版を書いた後に v7 を別に生成し、関門の件数だけを log に残す
  (``eventnews_fact_anchor_shadow``。本文・anchor は log に出さない)。配信は変わらない。

帰属の関門 (旗 ``EVENTNEWS_ENTITY_GATE``、``entity_grounding``) は上の 2 つの経路の中で効く:
on = 違反の行も落とす (number_unsupported と同じく作り直しはしない) / shadow = 落とさず件数だけ
``eventnews_entity_gate_shadow`` に残す / off = 従来と同一。

eventnews-v8 (旗 ``EVENTNEWS_SUBJECT_SCHEMA=1``、FACT_ANCHOR=on のときだけ): on の経路で
refine_v8.j2 と ``EventNewsDraftV8`` を使い、``v8_gate.apply_v8_gate`` (anchor・subject・
date / date_role・discrepancy の両側出典) の硬い違反の行を落とす (soft/note は記録のみ)。
shadow の経路 (FACT_ANCHOR=shadow) は v7 のまま。
"""

from __future__ import annotations

from collections.abc import Sequence

import structlog

from src.cti.actor_normalizer import load_actor_aliases
from src.eventnews import fact_anchor, handover, speaker_check, v8_gate, v8_rows
from src.eventnews.entity_grounding import EntityGate
from src.eventnews.generator import (
    _PROMPT_TEMPLATE_V7,
    _PROMPT_TEMPLATE_V8,
    _PROMPT_TEMPLATE_V9_SLIM,
    EVENT_NEWS_MAX_TOKENS,
    build_prompt,
    prompt_member_texts,
    select_members,
)
from src.eventnews.list_dedup import dedup_draft, repeated_field_counts
from src.eventnews.models import EventNewsDraft, MemberArticle
from src.pipeline.summary_repetition import RETRY_TEMPERATURE_DELTA
from src.tools.llm_client import LLMClient, LLMError
from src.tools.n20_flags import (
    FlagMode,
    eventnews_entity_gate_mode,
    eventnews_speaker_column_on,
    eventnews_split_discrepancy_on,
    eventnews_subject_schema_on,
)

_log = structlog.get_logger(__name__)

PROMPT_VERSION_V7 = "eventnews-v7"
PROMPT_VERSION_V8 = "eventnews-v8"
PROMPT_VERSION_V9_SLIM = "eventnews-v9-slim"


async def _call(
    llm: LLMClient,
    prompt: str,
    schema: type[fact_anchor.AnchoredEventNewsDraft] = fact_anchor.AnchoredEventNewsDraft,
) -> fact_anchor.AnchoredEventNewsDraft:
    from src.tools.provenance import prompt_scope

    with prompt_scope("eventnews/refine_v7.j2"):
        out: fact_anchor.AnchoredEventNewsDraft = await llm.generate_structured(
            prompt=prompt,
            schema=schema,
            temperature=0.2,
            max_tokens=EVENT_NEWS_MAX_TOKENS,
            think=False,
        )
    return out


def _entity_gate(selected: Sequence[MemberArticle], mode: FlagMode) -> EntityGate | None:
    """旗が off なら None (従来と同一)。媒体名は出典欄として違反に数えない。"""
    if mode == "off":
        return None
    return EntityGate(
        actors=load_actor_aliases(),
        attribution="\n".join(m.feed_title for m in selected),
    )


def _log_entity_shadow(
    raw: fact_anchor.AnchoredEventNewsDraft,
    texts: dict[int, str],
    gate: EntityGate,
    kept: fact_anchor.AnchorGateResult,
    *,
    path: str,
    item_id: str = "",
) -> None:
    """shadow: 帰属の違反の件数と、従来の関門を通った行のうち追加で落ちる行の数 (本文なし)。"""
    probe = fact_anchor.apply_anchor_gate(raw, texts, drop=False, entity_gate=gate)
    flagged = {(i.section, i.position) for i in probe.issues if i.kind in fact_anchor.ENTITY_KINDS}
    others = {
        (i.section, i.position) for i in kept.issues if i.kind not in fact_anchor.ENTITY_KINDS
    }
    _log.info(
        "eventnews_entity_gate_shadow",
        path=path,
        item_id=item_id,
        entity=fact_anchor.entity_issue_counts(probe.issues),
        lines_flagged=len(flagged),
        would_drop_extra=len(flagged - others),
    )


async def _generate_with_hedge_retry(
    llm: LLMClient,
    prompt: str,
    schema: type[fact_anchor.AnchoredEventNewsDraft],
    texts: dict[int, str],
    *,
    entity_gate: EntityGate | None,
    subject_gate: EntityGate | None,
) -> tuple[fact_anchor.AnchoredEventNewsDraft, bool]:
    """生成し、留保語の脱落があれば 1 回だけ作り直す (違反が減った方を採る)。"""
    raw = await _call(llm, prompt, schema)
    probe = fact_anchor.apply_anchor_gate(
        raw, texts, drop=False, entity_gate=entity_gate, subject_gate=subject_gate
    )
    if not probe.hedge_issues:
        return raw, False
    again = await _call(llm, prompt + "\n\n" + fact_anchor.hedge_rewrite_hint(probe), schema)
    again_issues = fact_anchor.apply_anchor_gate(
        again, texts, drop=False, entity_gate=entity_gate, subject_gate=subject_gate
    ).issues
    return (again if len(again_issues) < len(probe.issues) else raw), True


def _retry_hint(hedge_where: list[str], repeated: dict[str, int]) -> str:
    parts: list[str] = []
    if hedge_where:
        parts.append(
            "次の行は、anchor (原文) が留保・伝聞の語"
            " (allegedly / reportedly / とされる / 可能性 等) を含むのに、"
            "text が断定になっています。"
            "text に留保・帰属の語を残してください: " + ", ".join(hedge_where)
        )
    if repeated:
        parts.append(
            "前回の出力では同じ文が繰り返されました ("
            + ", ".join(sorted(repeated))
            + ")。同じ内容を繰り返さず、各節を 1 回ずつ簡潔に記述してください。"
        )
    return "\n\n".join(parts)


def _draft_rank(
    repeated: dict[str, int], issues: Sequence[fact_anchor.AnchorIssue]
) -> tuple[int, int]:
    """小さいほど良い: 反復ありを避け、同率なら hard 違反が少ない方を採る。"""
    return (1 if repeated else 0, sum(1 for i in issues if v8_gate.is_hard(i)))


async def _generate_v8_draft(
    llm: LLMClient,
    prompt: str,
    subject_gate: EntityGate | None,
    selected: Sequence[MemberArticle] = (),
) -> EventNewsDraft:
    """eventnews-v8 (EventNewsDraftV8 + v8_gate) で生成し、硬い違反の行を落とす。"""
    from src.tools.provenance import prompt_scope

    members = v8_gate.prompt_members(prompt)
    with prompt_scope("eventnews/refine_v8.j2"):
        raw: v8_rows.EventNewsDraftV8 = await llm.generate_structured(
            prompt=prompt,
            schema=v8_rows.EventNewsDraftV8,
            temperature=0.2,
            max_tokens=EVENT_NEWS_MAX_TOKENS,
            think=False,
        )
    issues = v8_gate.v8_issues(raw, members, subject_gate)
    hedge_where = [f"{i.section}[{i.position}]" for i in issues if i.kind == "hedge_dropped"]
    repeated = repeated_field_counts(raw)
    retried = False
    if hedge_where or repeated:
        with prompt_scope("eventnews/refine_v8.j2"):
            again: v8_rows.EventNewsDraftV8 = await llm.generate_structured(
                prompt=prompt + "\n\n" + _retry_hint(hedge_where, repeated),
                schema=v8_rows.EventNewsDraftV8,
                temperature=0.2 + RETRY_TEMPERATURE_DELTA if repeated else 0.2,
                max_tokens=EVENT_NEWS_MAX_TOKENS,
                think=False,
            )
        again_issues = v8_gate.v8_issues(again, members, subject_gate)
        again_rep = repeated_field_counts(again)
        if _draft_rank(again_rep, again_issues) < _draft_rank(repeated, issues):
            raw = again
        if repeated:
            _log.warning(
                "eventnews_repetition_detected",
                prompt_version=PROMPT_VERSION_V8,
                fields=repeated,
                resolved=not again_rep,
            )
        retried = True
    result = v8_gate.apply_v8_gate(raw, members, subject_gate, drop=True)
    _log.info(
        "eventnews_fact_anchor_gate",
        prompt_version=PROMPT_VERSION_V8,
        dropped=result.dropped,
        retried=retried,
        issues=fact_anchor.issue_counts(result.issues),
        facts=len(result.draft.facts),
    )
    if not result.draft.facts:
        raise LLMError("fact_anchor: all facts dropped by the v8 gate")
    draft, removed = dedup_draft(result.draft)
    if removed:
        _log.warning("eventnews_list_dedup", removed=removed)
    if selected:
        handover.record_captured_rows(handover.handover_facts(raw, selected))
    return draft


def v9_slim_schema() -> (
    type[v8_rows.EventNewsDraftV9Slim] | type[v8_rows.EventNewsDraftV9SlimSpeaker]
):
    """旗 EVENTNEWS_SPEAKER_COLUMN に応じた v9-slim スキーマを返す (既定は従来スキーマ)。"""
    if eventnews_speaker_column_on():
        return v8_rows.EventNewsDraftV9SlimSpeaker
    return v8_rows.EventNewsDraftV9Slim


async def _call_v9_slim(
    llm: LLMClient,
    prompt: str,
    members: v8_gate.PromptMembers,
    *,
    temperature: float,
) -> v8_rows.EventNewsDraftV9Slim:
    from src.tools.provenance import prompt_scope

    with prompt_scope("eventnews/refine_v9_slim.j2"):
        if eventnews_speaker_column_on():
            raw_sp: v8_rows.EventNewsDraftV9SlimSpeaker = await llm.generate_structured(
                prompt=prompt,
                schema=v8_rows.EventNewsDraftV9SlimSpeaker,
                temperature=temperature,
                max_tokens=v8_rows.SLIM_EVENT_NEWS_MAX_TOKENS,
                think=False,
            )
            checked = speaker_check.validate_speaker_rows(raw_sp.facts, members.texts)
            return raw_sp.model_copy(update={"facts": list(checked.rows)}).to_base_slim()
        raw_base: v8_rows.EventNewsDraftV9Slim = await llm.generate_structured(
            prompt=prompt,
            schema=v8_rows.EventNewsDraftV9Slim,
            temperature=temperature,
            max_tokens=v8_rows.SLIM_EVENT_NEWS_MAX_TOKENS,
            think=False,
        )
        return raw_base


async def _generate_v9_slim_draft(
    llm: LLMClient,
    prompt: str,
    subject_gate: EntityGate | None,
    selected: Sequence[MemberArticle] = (),
) -> EventNewsDraft:
    """eventnews-v9-slim (discrepancies 分離 + max_tokens=8192 + anchor 12〜160 字)。"""
    members = v8_gate.prompt_members(prompt)
    raw = await _call_v9_slim(llm, prompt, members, temperature=0.2)
    issues = v8_gate.v9_slim_issues(raw, members, subject_gate)
    hedge_where = [f"{i.section}[{i.position}]" for i in issues if i.kind == "hedge_dropped"]
    repeated = repeated_field_counts(raw)
    retried = False
    if hedge_where or repeated:
        again = await _call_v9_slim(
            llm,
            prompt + "\n\n" + _retry_hint(hedge_where, repeated),
            members,
            temperature=0.2 + RETRY_TEMPERATURE_DELTA if repeated else 0.2,
        )
        again_issues = v8_gate.v9_slim_issues(again, members, subject_gate)
        again_rep = repeated_field_counts(again)
        if _draft_rank(again_rep, again_issues) < _draft_rank(repeated, issues):
            raw = again
        if repeated:
            _log.warning(
                "eventnews_repetition_detected",
                prompt_version=PROMPT_VERSION_V9_SLIM,
                fields=repeated,
                resolved=not again_rep,
            )
        retried = True
    result = v8_gate.apply_v9_slim_gate(raw, members, subject_gate, drop=True)
    _log.info(
        "eventnews_fact_anchor_gate",
        prompt_version=PROMPT_VERSION_V9_SLIM,
        dropped=result.dropped,
        retried=retried,
        issues=fact_anchor.issue_counts(result.issues),
        facts=len(result.draft.facts),
    )
    if not result.draft.facts:
        raise LLMError("fact_anchor: all facts dropped by the v9-slim gate")
    draft, removed = dedup_draft(result.draft)
    if removed:
        _log.warning("eventnews_list_dedup", removed=removed)
    if selected:
        handover.record_captured_rows(handover.handover_facts(raw, selected))
    return draft


async def generate_anchored_draft(
    members: Sequence[MemberArticle],
    allowed_identifiers_text: str,
    llm: LLMClient,
    *,
    rewrite_hint: str = "",
) -> EventNewsDraft:
    """v7 (旗で v8 / v9-slim) で生成し、anchor / v8 / v9-slim の関門を通した本番の形を返す。"""
    selected, _ = select_members(members)
    texts = prompt_member_texts(selected)
    if eventnews_split_discrepancy_on():
        prompt = build_prompt(
            members,
            allowed_identifiers_text,
            rewrite_hint=rewrite_hint,
            template=_PROMPT_TEMPLATE_V9_SLIM,
        )
        return await _generate_v9_slim_draft(llm, prompt, _entity_gate(selected, "on"), selected)
    v8 = eventnews_subject_schema_on()
    if v8:
        prompt = build_prompt(
            members,
            allowed_identifiers_text,
            rewrite_hint=rewrite_hint,
            template=_PROMPT_TEMPLATE_V8,
        )
        return await _generate_v8_draft(llm, prompt, _entity_gate(selected, "on"), selected)
    prompt = build_prompt(
        members, allowed_identifiers_text, rewrite_hint=rewrite_hint, template=_PROMPT_TEMPLATE_V7
    )
    mode = eventnews_entity_gate_mode()
    gate = _entity_gate(selected, mode)
    applied = gate if mode == "on" else None
    raw, retried = await _generate_with_hedge_retry(
        llm,
        prompt,
        fact_anchor.AnchoredEventNewsDraft,
        texts,
        entity_gate=applied,
        subject_gate=None,
    )
    result = fact_anchor.apply_anchor_gate(
        raw, texts, drop=True, entity_gate=applied, subject_gate=None
    )
    _log.info(
        "eventnews_fact_anchor_gate",
        prompt_version=PROMPT_VERSION_V7,
        dropped=result.dropped,
        retried=retried,
        issues=fact_anchor.issue_counts(result.issues),
        facts=len(result.draft.facts),
    )
    if mode == "shadow" and gate is not None:
        _log_entity_shadow(raw, texts, gate, result, path="on")
    if not result.draft.facts:
        raise LLMError("fact_anchor: all facts dropped by the anchor gate")
    draft, removed = dedup_draft(result.draft)
    if removed:
        _log.warning("eventnews_list_dedup", removed=removed)
    return draft
