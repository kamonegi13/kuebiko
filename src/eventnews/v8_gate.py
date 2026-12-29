"""eventnews-v8 (n21) の行の関門をまとめて当てる (設計 §3)。LLM は呼ばない・純粋関数。

- facts・caveats: v7 の anchor の関門 + v8 の主体の関門 (``fact_anchor.line_issues``) +
  日付の関門 (``date_gate``)
- discrepancies: 相違の関門 (``discrepancy_gate``) + a 側の主体の関門 (conflict の行、subject が
  空でないとき)

違反は ``fact_anchor.AnchorIssue`` の並び。kind が ``soft:`` / ``note:`` で始まるものは記録用
(本番では落とさない。``is_hard`` が False)。描画済みのプロンプトから本文・媒体名・記事の時刻を
読み戻す補助 (``prompt_members``) も持つ (学習の関門と教師の組み立てが同じ照合範囲を使うため)。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from src.cti.japan_evidence import (
    JAPAN_MENTION_RE,
    has_japan_mention,
    has_japan_org_or_city_evidence,
    kb_japan_evidence_mode,
)
from src.eventnews.date_gate import date_findings
from src.eventnews.discrepancy_gate import discrepancy_findings
from src.eventnews.entity_grounding import EntityGate
from src.eventnews.fact_anchor import AnchorIssue, _line_findings
from src.eventnews.generator import parse_prompt_member_texts
from src.eventnews.list_dedup import dedup_items
from src.eventnews.models import EventNewsDraft
from src.eventnews.subject_gate import subject_findings
from src.eventnews.v8_rows import (
    SLIM_ANCHOR_MAX_CHARS,
    SLIM_ANCHOR_MIN_CHARS,
    SLIM_UNKNOWNS_MAX,
    EventNewsDraftV8,
    EventNewsDraftV9Slim,
    to_plain_draft,
    to_plain_slim_draft,
)
from src.tools.n20_flags import eventnews_unknowns_stated_mode
from src.tools.script_leak import find_cjk_residue, find_hangul_leaks

#: 後方互換エイリアス (正本は src.cti.japan_evidence.JAPAN_MENTION_RE、G-11)。
_JAPAN_MENTION_RE = JAPAN_MENTION_RE

_MEMBER_HEAD = re.compile(r"^\[(\d+)\] \*\*.*\*\* \((.*), ([^,()]*)\)$", re.M)
_MEMBERS_END = "\n## 識別子カタログ"


@dataclass(frozen=True)
class PromptMembers:
    """プロンプトの [N] → 見せた本文・媒体名・記事の時刻。"""

    texts: Mapping[int, str]
    outlets: Mapping[int, str]
    report_ts: Mapping[int, str]

    @property
    def attribution(self) -> str:
        return "\n".join(self.outlets[k] for k in sorted(self.outlets))


def prompt_members(prompt: str) -> PromptMembers:
    head = prompt.split(_MEMBERS_END, 1)[0]
    outlets: dict[int, str] = {}
    ts: dict[int, str] = {}
    for m in _MEMBER_HEAD.finditer(head):
        outlets[int(m.group(1))] = m.group(2)
        ts[int(m.group(1))] = m.group(3)
    return PromptMembers(parse_prompt_member_texts(prompt), outlets, ts)


def is_hard(issue: AnchorIssue) -> bool:
    return not issue.kind.startswith(("soft:", "note:"))


def v8_issues(
    draft: EventNewsDraftV8, members: PromptMembers, subject_gate: EntityGate | None
) -> tuple[AnchorIssue, ...]:
    """draft の全行の違反。``subject_gate`` が None なら主体の関門は当てない。"""
    issues: list[AnchorIssue] = []
    texts = members.texts
    for section in ("facts", "caveats"):
        for pos, row in enumerate(getattr(draft, section)):
            kinds = _line_findings(row, texts, section, None, subject_gate)
            if section == "facts" and not 1 <= row.source_index <= len(texts):
                kinds.append(("source_index_out_of_range", ""))
            kinds += date_findings(
                row.text, row.date, row.date_role, row.source_index, texts, members.report_ts
            )
            if find_hangul_leaks(row.text) or find_cjk_residue(row.text):
                kinds.append(("soft:foreign_script_leak", ""))
            issues.extend(AnchorIssue(section, pos, k, d) for k, d in kinds)
    for pos, d in enumerate(draft.discrepancies):
        kinds = discrepancy_findings(d, texts, members.outlets)
        if subject_gate is not None and d.kind == "conflict" and d.subject.strip():
            for f in subject_findings(
                d.text,
                d.anchor_a,
                d.subject,
                d.source_a,
                texts,
                subject_gate,
                section="discrepancies",
            ):
                kinds.append((f.kind, f.detail))
        issues.extend(AnchorIssue("discrepancies", pos, k, det) for k, det in kinds)
    return tuple(issues)


@dataclass(frozen=True)
class V8GateResult:
    """v8 関門の結果。``draft`` は保存の形 (date・subject・anchor・source_b なし)。"""

    draft: EventNewsDraft
    issues: tuple[AnchorIssue, ...]
    dropped: int


def apply_v8_gate(
    draft: EventNewsDraftV8,
    members: PromptMembers,
    subject_gate: EntityGate | None,
    *,
    drop: bool,
) -> V8GateResult:
    """v8 の 3 欄を検査し、``drop`` なら硬い違反 (``is_hard``) の行だけを落とす。"""
    issues = v8_issues(draft, members, subject_gate)
    if not drop:
        return V8GateResult(draft=to_plain_draft(draft), issues=issues, dropped=0)
    hard_pos: dict[str, set[int]] = {"facts": set(), "caveats": set(), "discrepancies": set()}
    for issue in issues:
        if is_hard(issue) and issue.section in hard_pos:
            hard_pos[issue.section].add(issue.position)
    kept = {
        sec: [row for pos, row in enumerate(getattr(draft, sec)) if pos not in hard_pos[sec]]
        for sec in ("facts", "caveats", "discrepancies")
    }
    dropped = sum(len(v) for v in hard_pos.values())
    cleaned = draft.model_copy(update=kept)
    return V8GateResult(draft=to_plain_draft(cleaned), issues=issues, dropped=dropped)


def v9_slim_issues(
    draft: EventNewsDraftV9Slim, members: PromptMembers, subject_gate: EntityGate | None
) -> tuple[AnchorIssue, ...]:
    """eventnews-v9-slim 本体の違反 (discrepancies なし、anchor 12〜160 字)。"""
    issues: list[AnchorIssue] = []
    texts = members.texts
    for section in ("facts", "caveats"):
        for pos, row in enumerate(getattr(draft, section)):
            kinds = _line_findings(
                row,
                texts,
                section,
                None,
                subject_gate,
                min_anchor=SLIM_ANCHOR_MIN_CHARS,
                max_anchor=SLIM_ANCHOR_MAX_CHARS,
            )
            if section == "facts" and not 1 <= row.source_index <= len(texts):
                kinds.append(("source_index_out_of_range", ""))
            kinds += date_findings(
                row.text, row.date, row.date_role, row.source_index, texts, members.report_ts
            )
            if find_hangul_leaks(row.text) or find_cjk_residue(row.text):
                kinds.append(("soft:foreign_script_leak", ""))
            issues.extend(AnchorIssue(section, pos, k, d) for k, d in kinds)
    return tuple(issues)


def _filter_ungrounded_japan_unknowns(
    unknowns: list[str],
    members: PromptMembers,
    *,
    subject_gate: EntityGate | None = None,
    kb: Any = None,
) -> tuple[list[str], int]:
    """``EVENTNEWS_UNKNOWNS_STATED=gate`` 時に未記載の日本向け unknowns 行を落とす。"""
    if eventnews_unknowns_stated_mode() != "gate" or not unknowns:
        return unknowns, 0
    if any(has_japan_mention(text) for text in members.texts.values()) or any(
        has_japan_mention(outlet) for outlet in members.outlets.values()
    ):
        return unknowns, 0
    # 消費者 #3: KB_JAPAN_EVIDENCE=1/shadow 時は構成記事の組織名から日本根拠を検査
    if kb_japan_evidence_mode() != "0" and subject_gate is not None:
        resolver = kb
        if resolver is None:
            from src.kb.resolver import get_default_resolver

            resolver = get_default_resolver()
        orgs = getattr(subject_gate, "victim_orgs", ()) or ()
        if orgs and has_japan_org_or_city_evidence(orgs=orgs, kb=resolver):
            return unknowns, 0
    kept = [u for u in unknowns if not has_japan_mention(u)]
    return kept, len(unknowns) - len(kept)


def apply_v9_slim_gate(
    draft: EventNewsDraftV9Slim,
    members: PromptMembers,
    subject_gate: EntityGate | None,
    *,
    drop: bool,
    kb: Any = None,
) -> V8GateResult:
    """v9-slim の facts/caveats を検査し、unknowns は重複排除後に SLIM_UNKNOWNS_MAX へ収める。"""
    issues = v9_slim_issues(draft, members, subject_gate)
    deduped_unknowns = dedup_items(draft.unknowns)[:SLIM_UNKNOWNS_MAX]
    filtered_unknowns, unknowns_dropped = _filter_ungrounded_japan_unknowns(
        deduped_unknowns, members, subject_gate=subject_gate, kb=kb
    )
    if not drop:
        plain = to_plain_slim_draft(draft.model_copy(update={"unknowns": filtered_unknowns}))
        return V8GateResult(draft=plain, issues=issues, dropped=unknowns_dropped)
    hard_pos: dict[str, set[int]] = {"facts": set(), "caveats": set()}
    for issue in issues:
        if is_hard(issue) and issue.section in hard_pos:
            hard_pos[issue.section].add(issue.position)
    kept = {
        sec: [row for pos, row in enumerate(getattr(draft, sec)) if pos not in hard_pos[sec]]
        for sec in ("facts", "caveats")
    }
    dropped = sum(len(v) for v in hard_pos.values()) + unknowns_dropped
    cleaned = draft.model_copy(update={**kept, "unknowns": filtered_unknowns})
    return V8GateResult(draft=to_plain_slim_draft(cleaned), issues=issues, dropped=dropped)
