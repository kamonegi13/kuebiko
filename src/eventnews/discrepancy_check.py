"""2+ 記事事象の媒体間相違チェック (eventnews-v9-slim、Step.DISCREPANCY_CHECK)。

eventnews 本体から ``discrepancies`` 欄を分離し、単記事の 93.4% 空配列事前確率や
長文 60 件生成の過負荷を避ける専用段。**2 件以上かつ独立媒体 (正規化後) が 2 つ以上**
の事象でのみ LLM を呼ぶ。

設計原則:
- 決定論の差異候補 (数量・日付・CVE・victim_org/actor 集合の差) を添えるが、
  **それだけを渡すと意味的な対立 (帰属の否定等) を取り逃す**ため、各記事の要旨
  (summary) と本文抜粋も併せて渡す。
- 出力は ``discrepancy_gate.discrepancy_findings`` (12〜160 字の両側逐語・異媒体)
  で検証し、硬い違反の行は落とす。失敗は fail-open で空リストを返す。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import jinja2
import structlog
from pydantic import BaseModel, ConfigDict, Field, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

from src.eventnews import discrepancy_gate, fact_anchor
from src.eventnews.date_gate import month_days
from src.eventnews.entity_grounding import EntityGate
from src.eventnews.generator import prompt_member_texts
from src.eventnews.models import DISCREPANCIES_MAX, FactItem, MemberArticle
from src.eventnews.subject_gate import subject_findings
from src.eventnews.v8_rows import (
    SLIM_ANCHOR_MAX_CHARS,
    SLIM_ANCHOR_MIN_CHARS,
    DiscrepancyV8,
)
from src.tools import env
from src.tools.llm_client import LLMClient, LLMError
from src.tools.llm_schema import require_all_properties
from src.tools.n20_flags import eventnews_conflict_rows_on
from src.tools.text_budget import InputBudget, excerpt_head_plus_windows

_log = structlog.get_logger(__name__)

_PROMPT_TEMPLATE = "eventnews/discrepancy_check.j2"
_PROMPTS_DIR = Path("prompts")
_CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)
_SUMMARY_CAP = 600
_EXCERPT_CAP = 1800
_WINDOW_EXCERPT_MAX_CHARS = 3600
_MAX_DIFF_WINDOWS = 3
_MAX_HINTS = 12
DISCREPANCY_CHECK_MAX_TOKENS = 2048
DISCREPANCY_WINDOW_EXCERPT_ENV = "DISCREPANCY_WINDOW_EXCERPT"
_ON_VALUES = frozenset({"1", "true", "yes", "on"})
#: conflict の行を旗で落としたときの記録名 (``eventnews_discrepancy_check`` ログの issues)
CONFLICT_FROZEN = "conflict_frozen"


def discrepancy_window_excerpt_enabled() -> bool:
    """``DISCREPANCY_WINDOW_EXCERPT=1`` 時のみ 1,800 字維持＋差異窓抜粋を使う (既定 0)。"""
    return env.flag(DISCREPANCY_WINDOW_EXCERPT_ENV, "0").strip().lower() in _ON_VALUES


class DiscrepancyCheckOutput(BaseModel):
    """discrepancy_check 専用ステップの構造化出力。"""

    model_config = ConfigDict(frozen=True)

    discrepancies: list[DiscrepancyV8] = Field(
        default_factory=list, json_schema_extra={"maxItems": DISCREPANCIES_MAX}
    )

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))


@dataclass(frozen=True)
class DiffCandidates:
    """異媒体記事のペアから決定論で抽出した差異候補 (見落とし低減の補助)。"""

    quantity_diffs: tuple[str, ...] = ()
    date_diffs: tuple[str, ...] = ()
    cve_diffs: tuple[str, ...] = ()
    entity_diffs: tuple[str, ...] = ()

    def as_lines(self) -> tuple[str, ...]:
        lines: list[str] = []
        if self.quantity_diffs:
            lines.append("数量・割合の差異候補: " + " / ".join(self.quantity_diffs[:_MAX_HINTS]))
        if self.date_diffs:
            lines.append("日付の差異候補: " + " / ".join(self.date_diffs[:_MAX_HINTS]))
        if self.cve_diffs:
            lines.append("CVE 記載差候補: " + " / ".join(self.cve_diffs[:_MAX_HINTS]))
        if self.entity_diffs:
            lines.append("組織・アクター記載差候補: " + " / ".join(self.entity_diffs[:_MAX_HINTS]))
        return tuple(lines)


def has_distinct_outlets(selected: Sequence[MemberArticle]) -> bool:
    """2 記事以上あり、かつ正規化後の媒体名が 2 種類以上あるか。"""
    if len(selected) < 2:
        return False
    outlets = {discrepancy_gate.normalize_outlet(m.feed_title) for m in selected}
    outlets.discard("")
    return len(outlets) >= 2


def _article_text(member: MemberArticle, shown_body: str) -> str:
    return f"{member.title}\n{member.summary}\n{shown_body}"


def _diff_label(prefix: str, per_outlet: Mapping[str, frozenset[str]]) -> tuple[str, ...]:
    all_vals = sorted(set().union(*per_outlet.values()))
    if len(all_vals) <= 1:
        return ()
    only_some = [v for v in all_vals if any(v not in s for s in per_outlet.values())]
    return tuple(f"{prefix}{v}" for v in only_some[:_MAX_HINTS])


def _extract_entities(member: MemberArticle, types: frozenset[str]) -> frozenset[str]:
    return frozenset(f"{t}:{v}" for t, v in member.entities if t in types)


def extract_diff_candidates(
    selected: Sequence[MemberArticle], texts: Mapping[int, str] | None = None
) -> DiffCandidates:
    """異媒体間の数量・日付・CVE・victim_org/actor 集合差を決定論で抽出する。"""
    if not has_distinct_outlets(selected):
        return DiffCandidates()
    shown = texts if texts is not None else prompt_member_texts(selected)
    q_by: dict[str, set[str]] = {}
    d_by: dict[str, set[str]] = {}
    c_by: dict[str, set[str]] = {}
    e_by: dict[str, set[str]] = {}
    target_types = frozenset({"victim_org", "actor"})
    for idx, member in enumerate(selected, start=1):
        outlet = discrepancy_gate.normalize_outlet(member.feed_title)
        if not outlet:
            continue
        blob = _article_text(member, shown.get(idx, member.body or ""))
        blob_no_cve = _CVE_RE.sub(" ", blob)
        q_by.setdefault(outlet, set()).update(
            fact_anchor.numeric_values(blob_no_cve, checked_only=True)
        )
        d_by.setdefault(outlet, set()).update(
            f"{m:02d}-{d:02d}" for m, d in sorted(month_days(blob))
        )
        c_by.setdefault(outlet, set()).update(c.upper() for c in _CVE_RE.findall(blob))
        e_by.setdefault(outlet, set()).update(_extract_entities(member, target_types))
    return DiffCandidates(
        quantity_diffs=_diff_label("", {k: frozenset(v) for k, v in q_by.items()}),
        date_diffs=_diff_label("", {k: frozenset(v) for k, v in d_by.items()}),
        cve_diffs=_diff_label("", {k: frozenset(v) for k, v in c_by.items()}),
        entity_diffs=_diff_label("", {k: frozenset(v) for k, v in e_by.items()}),
    )


def _prompt_env() -> jinja2.Environment:
    return jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(_PROMPTS_DIR)),
        autoescape=False,
        keep_trailing_newline=True,
    )


def _candidate_needles(candidates: DiffCandidates) -> list[str]:
    """DiffCandidates から 1,800 字以降の周辺窓抽出に使う検索語リストを組み立てる。"""
    needles: list[str] = []
    needles.extend(candidates.cve_diffs)
    needles.extend(candidates.quantity_diffs)
    for item in candidates.entity_diffs:
        val = item.split(":", 1)[1] if ":" in item else item
        if val:
            needles.append(val)
    for md in candidates.date_diffs:
        parts = md.split("-")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            m_int, d_int = int(parts[0]), int(parts[1])
            needles.extend((md, f"{m_int}/{d_int}", f"{m_int}月{d_int}日"))
        else:
            needles.append(md)
    return list(dict.fromkeys(n for n in needles if n))


def _raw_member_bodies(
    selected: Sequence[MemberArticle],
    texts: Mapping[int, str] | None = None,
) -> dict[int, str]:
    return {
        i: (texts[i] if texts is not None and i in texts else (m.body or m.summary or ""))
        for i, m in enumerate(selected, start=1)
    }


def _prepare_discrepancy_inputs(
    selected: Sequence[MemberArticle],
    *,
    texts: Mapping[int, str] | None = None,
) -> tuple[str, dict[int, str], tuple[str, ...], InputBudget]:
    """プロンプト・実際に提示した抜粋辞書・有効な差異候補行・InputBudget を一括算出する。"""
    if not discrepancy_window_excerpt_enabled():
        shown = texts if texts is not None else prompt_member_texts(selected)
        candidates = extract_diff_candidates(selected, shown)
        diff_lines = candidates.as_lines()
        shown_excerpts = {
            i: shown.get(i, m.body or "")[:_EXCERPT_CAP] for i, m in enumerate(selected, start=1)
        }
        orig_chars = sum(len(shown.get(i, m.body or "")) for i, m in enumerate(selected, start=1))
        emitted_chars = sum(len(v) for v in shown_excerpts.values())
        truncated = sum(
            1
            for i, m in enumerate(selected, start=1)
            if len(shown.get(i, m.body or "")) > _EXCERPT_CAP
        )
        budget = InputBudget(
            step="discrepancy_check",
            total_items=len(selected),
            included_items=len(selected),
            omitted_items=0,
            original_chars=orig_chars,
            emitted_chars=emitted_chars,
            truncated_items=truncated,
        )
    else:
        raw_bodies = _raw_member_bodies(selected, texts)
        raw_cands = extract_diff_candidates(selected, raw_bodies)
        needles = _candidate_needles(raw_cands)
        shown_excerpts = {}
        omitted_needles = 0
        truncated = 0
        for i, raw_text in raw_bodies.items():
            excerpt, _matched, dropped = excerpt_head_plus_windows(
                raw_text,
                _EXCERPT_CAP,
                needles,
                max_windows=_MAX_DIFF_WINDOWS,
                max_total_chars=_WINDOW_EXCERPT_MAX_CHARS,
            )
            shown_excerpts[i] = excerpt
            omitted_needles += len(dropped)
            if len(excerpt) < len(raw_text):
                truncated += 1
        effective_cands = extract_diff_candidates(selected, shown_excerpts)
        diff_lines = effective_cands.as_lines()
        budget = InputBudget(
            step="discrepancy_check",
            total_items=len(selected),
            included_items=len(selected),
            omitted_items=omitted_needles,
            original_chars=sum(len(v) for v in raw_bodies.values()),
            emitted_chars=sum(len(v) for v in shown_excerpts.values()),
            truncated_items=truncated,
        )

    articles = [
        {
            "index": i,
            "title": m.title[:300],
            "outlet": m.feed_title[:160],
            "anchor": m.anchor_ts.isoformat(),
            "summary": (m.summary or "")[:_SUMMARY_CAP],
            "body": shown_excerpts[i],
        }
        for i, m in enumerate(selected, start=1)
    ]
    prompt = (
        _prompt_env()
        .get_template(_PROMPT_TEMPLATE)
        .render(
            articles=articles,
            diff_lines=diff_lines,
        )
    )
    return prompt, shown_excerpts, diff_lines, budget


def build_discrepancy_prompt_with_texts(
    selected: Sequence[MemberArticle],
    *,
    texts: Mapping[int, str] | None = None,
) -> tuple[str, dict[int, str]]:
    """``prompts/eventnews/discrepancy_check.j2`` と提示した ``shown_excerpt`` 辞書を返す。"""
    prompt, shown_excerpts, _diff_lines, _budget = _prepare_discrepancy_inputs(
        selected, texts=texts
    )
    return prompt, shown_excerpts


def build_discrepancy_prompt(
    selected: Sequence[MemberArticle],
    *,
    texts: Mapping[int, str] | None = None,
) -> str:
    """``prompts/eventnews/discrepancy_check.j2`` を render する。"""
    prompt, _shown = build_discrepancy_prompt_with_texts(selected, texts=texts)
    return prompt


def filter_discrepancies(
    rows: Sequence[DiscrepancyV8],
    selected: Sequence[MemberArticle],
    texts: Mapping[int, str],
    *,
    subject_gate: EntityGate | None = None,
) -> tuple[list[FactItem], int, dict[str, int]]:
    """``discrepancy_gate`` (12〜160 字・異媒体両側逐語) を通し、通過行を ``FactItem`` 化。

    conflict の行は既定で落とす (``conflict_frozen``)。モデルが書かないことに頼らず、
    仕組みで止める。``EVENTNEWS_CONFLICT_ROWS=1`` で従来どおり関門に通す。
    """
    outlets = {i: m.feed_title for i, m in enumerate(selected, start=1)}
    keep_conflict = eventnews_conflict_rows_on()
    kept: list[FactItem] = []
    counts: dict[str, int] = {}
    dropped = 0
    for row in rows:
        if row.kind == "conflict" and not keep_conflict:
            counts[CONFLICT_FROZEN] = counts.get(CONFLICT_FROZEN, 0) + 1
            dropped += 1
            continue
        findings = discrepancy_gate.discrepancy_findings(
            row,
            texts,
            outlets,
            min_anchor=SLIM_ANCHOR_MIN_CHARS,
            max_anchor=SLIM_ANCHOR_MAX_CHARS,
        )
        if subject_gate is not None and row.kind == "conflict" and row.subject.strip():
            findings.extend(
                (f.kind, f.detail)
                for f in subject_findings(
                    row.text,
                    row.anchor_a,
                    row.subject,
                    row.source_a,
                    texts,
                    subject_gate,
                    section="discrepancies",
                )
            )
        hard = [k for k, _ in findings if not k.startswith(("soft:", "note:"))]
        for k, _ in findings:
            counts[k] = counts.get(k, 0) + 1
        if hard:
            dropped += 1
            continue
        kept.append(row.to_plain())
    return kept, dropped, counts


def skip_reason(selected: Sequence[MemberArticle]) -> str | None:
    """IN-01: 食い違い step を呼ばない理由を返す (呼ぶべきなら None)。"""
    if not eventnews_conflict_rows_on():
        return "rows_off"
    if not has_distinct_outlets(selected):
        return "one_outlet"
    if discrepancy_window_excerpt_enabled():
        if not extract_diff_candidates(selected, _raw_member_bodies(selected)).as_lines():
            return "no_candidate"
    elif not extract_diff_candidates(selected).as_lines():
        return "no_candidate"
    return None


def should_check(selected: Sequence[MemberArticle]) -> bool:
    """conflict の行を出さない間は呼ばない。出すときも、比べる値が無ければ呼ばない。"""
    return skip_reason(selected) is None


async def check_discrepancies(
    selected: Sequence[MemberArticle],
    llm: LLMClient,
    *,
    subject_gate: EntityGate | None = None,
    item_id: str = "",
) -> list[FactItem]:
    """異媒体の 2+ 記事事象でのみ相違チェックを実行する (fail-open)。"""
    reason = skip_reason(selected)
    if reason is not None:
        _log.info(
            "eventnews_discrepancy_skipped",
            item_id=item_id,
            reason=reason,
            articles=len(selected),
        )
        return []
    use_window = discrepancy_window_excerpt_enabled()
    if use_window:
        prompt, filter_texts, diff_lines, budget = _prepare_discrepancy_inputs(selected)
        if not diff_lines:
            _log.info(
                "eventnews_discrepancy_skipped",
                item_id=item_id,
                reason="no_shown_candidate",
                articles=len(selected),
            )
            return []
    else:
        filter_texts = prompt_member_texts(selected)
        prompt, _shown, _diff_lines, budget = _prepare_discrepancy_inputs(
            selected, texts=filter_texts
        )
    from src.tools.provenance import budget_scope, prompt_scope

    try:
        with prompt_scope("eventnews/discrepancy_check.j2"), budget_scope(budget):
            out = await llm.generate_structured(
                prompt=prompt,
                schema=DiscrepancyCheckOutput,
                temperature=0.1,
                max_tokens=DISCREPANCY_CHECK_MAX_TOKENS,
                think=False,
            )
    except LLMError as exc:
        _log.warning("eventnews_discrepancy_check_failed", item_id=item_id, error=str(exc))
        return []
    kept, dropped, counts = filter_discrepancies(
        out.discrepancies, selected, filter_texts, subject_gate=subject_gate
    )
    _log.info(
        "eventnews_discrepancy_check",
        item_id=item_id,
        articles=len(selected),
        raw=len(out.discrepancies),
        kept=len(kept),
        dropped=dropped,
        issues=counts,
        min_anchor=SLIM_ANCHOR_MIN_CHARS,
        max_anchor=SLIM_ANCHOR_MAX_CHARS,
        prompt_chars=len(prompt),
    )
    return kept
