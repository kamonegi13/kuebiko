"""M14: step ごとのプロンプト再構成 (rebuild) と機械採点 (score) のレジストリ。"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ValidationError

from src.cti.judgment_classifier import JudgmentOut, build_judgment_prompt
from src.eventnews import generator as eventnews_gen
from src.eventnews import v8_gate, v8_rows
from src.eventnews.event_kind import KindVerdict
from src.eventnews.identifier_gate import member_text
from src.eventnews.models import MemberArticle
from src.pipeline.summary import SummaryOutput
from src.synthesis.grounded.incremental import _WireDetectResult, _WireIncremental
from src.tools.article_triage import TriageDecision
from src.tools.identifier_catalog import build_catalog, render_catalog
from src.tools.model_tiers import Step


class TextOutput(BaseModel):
    """自由文出力 step (翻訳・散文等) 用の薄いラッパ。"""

    text: str


class PirJudgeOutput(BaseModel):
    """PIR 主題判定の構造化出力 (互換ラッパ)。"""

    matched: bool = False
    reason: str = ""


@dataclass(frozen=True)
class ReplayStep:
    """再生対象の 1 step の定義 (M14 インターフェース仕様)。"""

    step: Step
    product_kind: str
    rebuild: Callable[[Mapping[str, Any]], str]
    schema: type[BaseModel]
    score: Callable[[str, str], Mapping[str, float]]


_PROMPT_HEADER_RE = re.compile(
    r"^\[(\d+)\] \*\*(.+)\*\* \((.+), (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\)$",
    re.M,
)


def _parse_ts(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        text = raw.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime(2026, 12, 1, 0, 0, tzinfo=UTC)


def parse_members_from_prompt(prompt_text: str) -> list[MemberArticle]:
    """保存済み ``prompt_text`` の ``[N] **title** (source, YYYY-MM-DD HH:MM)`` 節から復元する。"""
    body_section = prompt_text.split("\n## 識別子カタログ", 1)[0]
    headers = list(_PROMPT_HEADER_RE.finditer(body_section))
    members: list[MemberArticle] = []
    for idx, m in enumerate(headers):
        end = headers[idx + 1].start() if idx + 1 < len(headers) else len(body_section)
        num = m.group(1)
        title = m.group(2)
        feed_title = m.group(3)
        ts = _parse_ts(m.group(4))
        content = body_section[m.end() : end].strip()
        members.append(
            MemberArticle(
                article_id=f"prompt-member-{num}",
                title=title,
                url=f"https://example.invalid/{num}",
                feed_title=feed_title,
                feed_url="",
                host="example.invalid",
                importance="medium",
                category="incident",
                status="posted",
                anchor_ts=ts,
                summary=content,
                body=content,
                entities=frozenset(),
            )
        )
    return members


def _member_from_dict(raw: Mapping[str, Any]) -> MemberArticle:
    url = str(raw.get("url") or "")
    host = str(raw.get("host") or (urlparse(url).hostname or ""))
    ts = _parse_ts(raw.get("anchor_ts") or raw.get("published_at") or raw.get("created_at"))
    return MemberArticle(
        article_id=str(raw.get("article_id") or ""),
        title=str(raw.get("title") or ""),
        url=url,
        feed_title=str(raw.get("feed_title") or ""),
        feed_url=str(raw.get("feed_url") or ""),
        host=host,
        importance=str(raw.get("importance") or "medium"),
        category=str(raw.get("category") or "incident"),
        status=str(raw.get("status") or "posted"),
        anchor_ts=ts,
        summary=str(raw.get("summary") or ""),
        body=str(raw.get("body") or ""),
        entities=frozenset(),
    )


def _rebuild_event_news(input_json: Mapping[str, Any]) -> str:
    raw_members = input_json.get("members")
    if isinstance(raw_members, list) and raw_members:
        members = [_member_from_dict(m) for m in raw_members if isinstance(m, Mapping)]
    elif isinstance(input_json.get("prompt_text"), str):
        members = parse_members_from_prompt(str(input_json["prompt_text"]))
    else:
        raise ValueError("event_news input_json requires 'members' or 'prompt_text'")

    allowed_text = input_json.get("allowed_identifiers_text")
    if not isinstance(allowed_text, str):
        selected, _ = eventnews_gen.select_members(members)
        catalog = build_catalog([member_text(m) for m in selected])
        allowed_text = render_catalog(catalog)

    rewrite_hint = str(input_json.get("rewrite_hint") or "")
    template = input_json.get("template")
    return eventnews_gen.build_prompt(
        members,
        allowed_text,
        rewrite_hint=rewrite_hint,
        template=str(template) if template else None,
    )


def _score_event_news(prompt: str, output: str) -> Mapping[str, float]:
    metrics: dict[str, float] = {
        "parsed_ok": 0.0,
        "output_chars": float(len(output)),
        "facts_count": 0.0,
        "caveats_count": 0.0,
        "unknowns_count": 0.0,
        "unknowns_empty": 0.0,
        "caveats_empty": 0.0,
        "gate_issues": 0.0,
    }
    try:
        data = json.loads(output)
        draft = v8_rows.EventNewsDraftV9Slim.model_validate(data)
    except (ValueError, ValidationError):
        return metrics

    metrics["parsed_ok"] = 1.0
    metrics["facts_count"] = float(len(draft.facts))
    metrics["caveats_count"] = float(len(draft.caveats))
    metrics["unknowns_count"] = float(len(draft.unknowns))
    metrics["unknowns_empty"] = 1.0 if not draft.unknowns else 0.0
    metrics["caveats_empty"] = 1.0 if not draft.caveats else 0.0
    try:
        members = v8_gate.prompt_members(prompt)
        issues = v8_gate.v9_slim_issues(draft, members, None)
        metrics["gate_issues"] = float(len(issues))
    except Exception:  # noqa: BLE001
        metrics["gate_issues"] = -1.0
    return metrics


def _generic_json_score(
    schema: type[BaseModel],
    prompt: str,
    output: str,
) -> dict[str, float]:
    del prompt
    metrics: dict[str, float] = {
        "parsed_ok": 0.0,
        "output_chars": float(len(output)),
    }
    try:
        data = json.loads(output)
        schema.model_validate(data)
    except (ValueError, ValidationError):
        return metrics
    metrics["parsed_ok"] = 1.0
    return metrics


def _rebuild_prompt_or_template(input_json: Mapping[str, Any], *, step_name: str) -> str:
    if isinstance(input_json.get("prompt_text"), str) and str(input_json["prompt_text"]):
        return str(input_json["prompt_text"])
    if isinstance(input_json.get("prompt"), str) and str(input_json["prompt"]):
        return str(input_json["prompt"])
    raise ValueError(f"{step_name} input_json requires 'prompt_text' or structured fields")


def _rebuild_judgment(input_json: Mapping[str, Any]) -> str:
    if "title" in input_json and ("body" in input_json or "summary" in input_json):
        return build_judgment_prompt(
            title=str(input_json.get("title") or ""),
            category=str(input_json.get("category") or "incident"),
            body=str(input_json.get("body") or input_json.get("summary") or ""),
            published=str(input_json.get("published") or input_json.get("published_at") or ""),
            candidates=[],
        )
    return _rebuild_prompt_or_template(input_json, step_name="judgment_classify")


def _score_judgment(prompt: str, output: str) -> Mapping[str, float]:
    base = _generic_json_score(JudgmentOut, prompt, output)
    if base["parsed_ok"] < 1.0:
        return base
    obj = JudgmentOut.model_validate(json.loads(output))
    base["intent_is_unknown"] = 1.0 if obj.intent in ("", "unknown") else 0.0
    base["intent_is_low"] = 1.0 if obj.confidence == "low" else 0.0
    base["article_type_breaking"] = 1.0 if obj.article_type == "breaking" else 0.0
    return base


def _score_summary(prompt: str, output: str) -> Mapping[str, float]:
    base = _generic_json_score(SummaryOutput, prompt, output)
    if base["parsed_ok"] < 1.0:
        return base
    obj = SummaryOutput.model_validate(json.loads(output))
    base["mitre_count"] = float(len(obj.mitre_techniques))
    base["analyst_note_empty"] = 1.0 if not (obj.analyst_note or "").strip() else 0.0
    return base


def _score_triage(prompt: str, output: str) -> Mapping[str, float]:
    base = _generic_json_score(TriageDecision, prompt, output)
    if base["parsed_ok"] < 1.0:
        return base
    obj = TriageDecision.model_validate(json.loads(output))
    base["is_high"] = 1.0 if obj.importance == "high" else 0.0
    base["is_low"] = 1.0 if obj.importance == "low" else 0.0
    return base


def _score_incremental(prompt: str, output: str) -> Mapping[str, float]:
    base = _generic_json_score(_WireIncremental, prompt, output)
    if base["parsed_ok"] < 1.0:
        return base
    obj = _WireIncremental.model_validate(json.loads(output))
    base["implication_empty"] = 1.0 if not (obj.implication or "").strip() else 0.0
    base["evidence_count"] = float(len(obj.evidence))
    return base


def _score_event_kind(prompt: str, output: str) -> Mapping[str, float]:
    base = _generic_json_score(KindVerdict, prompt, output)
    if base["parsed_ok"] < 1.0:
        return base
    obj = KindVerdict.model_validate(json.loads(output))
    base["kind_is_other"] = 1.0 if obj.kind == "other" else 0.0
    return base


def _score_text(_prompt: str, output: str) -> Mapping[str, float]:
    stripped = output.strip()
    return {
        "parsed_ok": 1.0 if stripped else 0.0,
        "output_chars": float(len(stripped)),
    }


REPLAY_STEPS: dict[str, ReplayStep] = {
    "event_news": ReplayStep(
        step=Step.EVENT_NEWS,
        product_kind="eventnews",
        rebuild=_rebuild_event_news,
        schema=v8_rows.EventNewsDraftV9Slim,
        score=_score_event_news,
    ),
    "article_summary": ReplayStep(
        step=Step.ARTICLE_SUMMARY,
        product_kind="article_summary",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="article_summary"),
        schema=SummaryOutput,
        score=_score_summary,
    ),
    "triage": ReplayStep(
        step=Step.TRIAGE,
        product_kind="triage",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="triage"),
        schema=TriageDecision,
        score=_score_triage,
    ),
    "judgment_classify": ReplayStep(
        step=Step.JUDGMENT_CLASSIFY,
        product_kind="judgment_classify",
        rebuild=_rebuild_judgment,
        schema=JudgmentOut,
        score=_score_judgment,
    ),
    "pir_llm_judge": ReplayStep(
        step=Step.PIR_LLM_JUDGE,
        product_kind="pir_llm_judge",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="pir_llm_judge"),
        schema=PirJudgeOutput,
        score=lambda p, o: _generic_json_score(PirJudgeOutput, p, o),
    ),
    "pir_daily_focus": ReplayStep(
        step=Step.PIR_DAILY_FOCUS,
        product_kind="pir_daily_focus",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="pir_daily_focus"),
        schema=TextOutput,
        score=_score_text,
    ),
    "pir_spotlight": ReplayStep(
        step=Step.PIR_SPOTLIGHT,
        product_kind="spotlight",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="pir_spotlight"),
        schema=TextOutput,
        score=_score_text,
    ),
    "synthesis_analysis": ReplayStep(
        step=Step.SYNTHESIS_ANALYSIS,
        product_kind="synthesis_analysis",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="synthesis_analysis"),
        schema=_WireIncremental,
        score=_score_incremental,
    ),
    "synthesis_narrative": ReplayStep(
        step=Step.SYNTHESIS_NARRATIVE,
        product_kind="synthesis_overall_assessment",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="synthesis_narrative"),
        schema=TextOutput,
        score=_score_text,
    ),
    "event_kind": ReplayStep(
        step=Step.EVENT_KIND,
        product_kind="event_kind",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="event_kind"),
        schema=KindVerdict,
        score=_score_event_kind,
    ),
    "detect_claim_write": ReplayStep(
        step=Step.DETECT_CLAIM_WRITE,
        product_kind="detect_claim_write",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="detect_claim_write"),
        schema=_WireDetectResult,
        score=lambda p, o: _generic_json_score(_WireDetectResult, p, o),
    ),
    "title_translate": ReplayStep(
        step=Step.ARTICLE_TRANSLATE,
        product_kind="title_translate",
        rebuild=lambda inp: _rebuild_prompt_or_template(inp, step_name="title_translate"),
        schema=TextOutput,
        score=_score_text,
    ),
}
