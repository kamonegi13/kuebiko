"""状況総括の冒頭の「総括」(旗 ``SYNTHESIS_OVERALL_ASSESSMENT=0|shadow|1``)。

設計: docs/synthesis_overall_assessment.md。入力 (前期間との差・新しい主体と手口・常設の問いの動き・
S3・日本) はコード (``overall_inputs`` / ``overall_history``)、文 (2〜4 文) は narrative ティアの
モデル (総括の描画と同じ client)、関門 (``overall_gates``) を通らない欄は決定論の文。

- 0 (コードの既定) = 何もしない (出力はこのモジュールが無いときとバイト一致)
- shadow (compose の既定) = 節が決まった後に総括を別に作り、ローカルの JSONL
  (``SYNTHESIS_OVERALL_SHADOW_DIR``) に 1 期間 1 行で追記 + ログ
  ``synthesis_overall_assessment_shadow`` (件数のみ)。配信は不変・失敗しても配信に影響しない
- 1 = 見出しを総括に置き換え、件数の文 (旧 P3 の件数を先頭に置く文) は比重の節の先頭の
  「内訳:」の行へ移す。パターン版 (``SYNTHESIS_PATTERNS``) の属性が無ければ何もしない
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

from src.logging_config import get_logger
from src.ops.generation_inputs import record_sent
from src.storage.records import StatusSynthesisRecord
from src.storage.repo_judgment_attrs import JudgmentAttrs
from src.synthesis.grounded.estimate import Estimate
from src.synthesis.grounded.headline_pattern import count_sentence
from src.synthesis.grounded.overall_gates import OverallTexts, fallback_texts, gate_overall
from src.synthesis.grounded.overall_inputs import (
    CONF_JA,
    OverallInputs,
    WindowSnapshot,
    build_overall_inputs,
    snapshot,
)
from src.synthesis.grounded.passes import _render
from src.synthesis.grounded.patterns import PatternPlan
from src.tools import env
from src.tools.llm_client import LLMClient
from src.tools.llm_schema import require_all_properties
from src.tools.provenance import capture_sent, prompt_scope

_log = get_logger(__name__)

FLAG_ENV = "SYNTHESIS_OVERALL_ASSESSMENT"
SHADOW_DIR_ENV = "SYNTHESIS_OVERALL_SHADOW_DIR"
DEFAULT_SHADOW_DIR = "/app/data/eval/synthesis_overall_shadow"
TEMPLATE = "synthesis/overall_assessment.j2"
SHADOW_EVENT = "synthesis_overall_assessment_shadow"
BREAKDOWN_PREFIX = "内訳: "
_TEMPERATURE = 0.2
_MAX_TOKENS = 1200
Mode = Literal["0", "shadow", "1"]


def overall_mode() -> Mode:
    v = env.flag(FLAG_ENV, "1").strip().lower()
    return v if v in ("shadow", "1") else "0"  # type: ignore[return-value]


class WireOverall(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pattern_note: str = ""
    entity_note: str = ""
    japan_note: str = ""

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))


@dataclass(frozen=True)
class OverallResult:
    texts: OverallTexts
    llm_called: bool
    llm_failed: bool = False


def build_prompt(inp: OverallInputs) -> str:
    return _render(
        TEMPLATE,
        period_label=inp.period_label,
        confidence=inp.confidence,
        comparable=inp.comparable,
        has_trend=inp.has_trend,
        small_sample=inp.small_sample,
        previous_note=inp.previous_note,
        deltas=list(inp.deltas),
        patterns=list(inp.patterns),
        s3_cases=list(inp.s3_cases),
        s3_details=list(inp.s3_details),
        entities=list(inp.entities),
        history_windows=inp.history_windows,
        standing=list(inp.standing),
        standing_total=inp.standing_total,
        japan=inp.japan,
        japan_s3=inp.japan_s3,
        japan_cases=list(inp.japan_cases),
        japan_details=list(inp.japan_details),
    )


async def generate_overall(*, llm: LLMClient, inp: OverallInputs, product_id: str) -> OverallResult:
    """LLM で 3 欄を書かせて関門に通す。動いた事案が無い日・失敗は決定論の文。"""
    if inp.total.current == 0:
        return OverallResult(fallback_texts(inp, "no_cases"), llm_called=False)
    prompt = build_prompt(inp)
    with capture_sent() as sent:
        try:
            with prompt_scope("synthesis/overall_assessment.j2"):
                raw: WireOverall = await llm.generate_structured(
                    prompt,
                    WireOverall,
                    temperature=_TEMPERATURE,
                    max_tokens=_MAX_TOKENS,
                    think=False,
                )
        except Exception as e:  # noqa: BLE001 — 総括の失敗は決定論の文に倒す
            _log.warning("synthesis_overall_assessment_llm_failed", error_type=type(e).__name__)
            return OverallResult(
                fallback_texts(inp, "llm_failed"), llm_called=True, llm_failed=True
            )
        finally:
            record_sent(
                sent=sent,
                product_kind="synthesis_overall_assessment",
                product_id=product_id,
                step="synthesis_render",
                input_data=lambda: inputs_summary(inp),
            )
    entity_note = raw.entity_note if inp.entities else ""
    japan_note = raw.japan_note if inp.japan_cases else ""
    return OverallResult(
        gate_overall(raw.pattern_note, entity_note, japan_note, inp), llm_called=True
    )


def inputs_summary(inp: OverallInputs) -> dict[str, Any]:
    """入力の件数の要約 (JSONL・generation_inputs 用。事案の題も含む = ローカルのみ)。"""
    return {
        "comparable": inp.comparable,
        "previous_note": inp.previous_note,
        "confidence": inp.confidence,
        "small_sample": inp.small_sample,
        "deltas": [asdict(d) | {"word": d.word} for d in inp.deltas],
        "patterns": [asdict(p) for p in inp.patterns],
        "entities": [asdict(e) for e in inp.entities],
        "standing": [asdict(m) for m in inp.standing],
        "standing_total": inp.standing_total,
        "s3_cases": list(inp.s3_cases),
        "japan_cases": list(inp.japan_cases),
        "japan_s3": inp.japan_s3,
    }


_CONF_KEY: Mapping[str, str] = {v: k for k, v in CONF_JA.items()}


def build_overall_structured(inp: OverallInputs, texts: OverallTexts) -> dict[str, Any]:
    """UI 描画用の構造化総括 dict (status_synthesis.tradecraft.overall_assessment)。"""
    top_patterns: list[dict[str, Any]] = []
    if inp.patterns:
        max_count = max(p.count for p in inp.patterns)
        top_patterns = [
            {"label": p.label, "count": p.count, "s3": p.s3}
            for p in inp.patterns
            if p.count == max_count
        ]
    trends = sorted(
        (d for d in inp.deltas if d.is_trend),
        key=lambda d: -abs(d.current - (d.previous or 0)),
    )[:3]
    conf_label = "" if inp.total.current == 0 else inp.confidence
    return {
        "version": 1,
        "confidence": _CONF_KEY.get(conf_label, ""),
        "confidence_label": conf_label,
        "total": inp.total.current,
        "previous_total": inp.total.previous,
        "comparable": inp.comparable,
        "previous_note": inp.previous_note,
        "s3": inp.s3.current,
        "japan": inp.japan.current,
        "japan_s3": inp.japan_s3,
        "top_patterns": top_patterns,
        "deltas": [
            {
                "label": d.label,
                "current": d.current,
                "previous": d.previous,
                "direction": d.direction,
                "word": d.word,
            }
            for d in trends
        ],
        "new_entities": [
            {"category": e.category, "key": e.key, "label": e.label, "status": e.status}
            for e in inp.entities
            if e.status == "new" and e.category == "actor"
        ][:5],
        "returning_entities": [
            {"category": e.category, "key": e.key, "label": e.label, "status": e.status}
            for e in inp.entities
            if e.status == "returning" and e.category == "actor"
        ][:5],
        "history_windows": inp.history_windows,
        "pattern_note": texts.overall_note,
        "entity_note": texts.entity_note,
        "japan_note": texts.japan_note,
        "standing_moves": [
            {
                "question": m.question,
                "move": m.move,
                "confidence": _CONF_KEY.get(m.confidence, ""),
                "answer": m.answer,
            }
            for m in inp.standing
        ],
    }


def _merge_tradecraft(raw: str | None, structured: Mapping[str, Any]) -> str:
    try:
        data = json.loads(raw) if raw else {}
    except (json.JSONDecodeError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data["overall_assessment"] = dict(structured)
    return json.dumps(data, ensure_ascii=False)


def apply_to_record(
    record: StatusSynthesisRecord,
    texts: OverallTexts,
    plan: PatternPlan,
    *,
    structured: Mapping[str, Any] | None = None,
) -> StatusSynthesisRecord:
    """旗 1: 見出し = 総括、件数の文は比重の節の先頭の「内訳:」へ (件数は支えに回す)。"""
    counts = count_sentence(plan)
    weight = record.weight_section
    if counts:
        line = f"{BREAKDOWN_PREFIX}{counts}"
        weight = f"{line}\n\n{weight}" if weight else line
    updates: dict[str, Any] = {"headline": texts.text, "weight_section": weight}
    if structured is not None:
        updates["tradecraft"] = _merge_tradecraft(record.tradecraft, structured)
    return record.model_copy(update=updates)


#: 判定役の材料に残す、判定あたりの根拠の抜粋の上限
JUDGE_EXCERPTS = 3


def judge_material(est: Estimate) -> list[dict[str, Any]]:
    """全判定の claim・動き・確度と根拠の抜粋 (判定あたり ``JUDGE_EXCERPTS`` 件)。"""
    return [
        {
            "id": j.id,
            "claim": j.claim,
            "delta_type": j.delta_type,
            "confidence": j.confidence,
            "excerpts": [e.excerpt for e in j.evidence[:JUDGE_EXCERPTS]],
        }
        for j in est.judgments
    ]


def shadow_dir() -> Path:
    return Path(env.flag(SHADOW_DIR_ENV, DEFAULT_SHADOW_DIR))


def append_shadow_row(
    *,
    est: Estimate,
    period_label: str,
    model: str,
    inp: OverallInputs,
    result: OverallResult,
    delivered: StatusSynthesisRecord,
    plan: PatternPlan,
    history_starts: tuple[str, ...] = (),
    now: datetime | None = None,
) -> Path | None:
    """月ごとの JSONL に 1 行追記する (配信した見出しと並べ、盲検の比較の材料にする)。

    朝の版の estimate は夕方の版が上書きするため、判定役の材料 (判定の claim と根拠の抜粋) も
    行に残す (ローカルのみ)。旗 1 で配信される形 (``on_*``) も同じ関数で組んで残す。
    """
    at = now or datetime.now(UTC)
    on = apply_to_record(delivered, result.texts, plan)
    row = {
        "recorded_at": at.isoformat(),
        "period_type": est.period_type,
        "period_label": period_label,
        "period_start": est.period_start.isoformat(),
        "model": model,
        "llm_called": result.llm_called,
        "llm_failed": result.llm_failed,
        "replaced": result.texts.replaced,
        "assessment": {
            "overall": result.texts.overall,
            "change": result.texts.change,
            "japan": result.texts.japan,
            "text": result.texts.text,
        },
        "inputs": inputs_summary(inp),
        "history_starts": list(history_starts),
        "delivered_headline": delivered.headline,
        "delivered_weight_section": delivered.weight_section,
        "on_headline": on.headline,
        "on_weight_section": on.weight_section,
        "judge_input": judge_material(est),
    }
    try:
        out_dir = shadow_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{at.strftime('%Y-%m')}.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001 — shadow の記録は配信に影響させない
        _log.warning("synthesis_overall_shadow_write_failed", error_type=type(e).__name__)
        return None
    return path


def _log_shadow(inp: OverallInputs, result: OverallResult, period_type: str) -> None:
    _log.info(
        SHADOW_EVENT,
        period_type=period_type,
        cases=inp.total.current,
        prev_cases=inp.total.previous,
        comparable=inp.comparable,
        trend_items=sum(d.is_trend for d in inp.deltas),
        new_entities=sum(e.status == "new" for e in inp.entities),
        returning_entities=sum(e.status == "returning" for e in inp.entities),
        standing_moved=len(inp.standing),
        llm_called=result.llm_called,
        llm_failed=result.llm_failed,
        fields_replaced=len(result.texts.replaced),
        replaced_reasons=sorted(set(result.texts.replaced.values())),
    )


@lru_cache(maxsize=1)
def _technique_names() -> Mapping[str, str]:
    from src.synthesis.grounded.pattern_render import _technique_names as names

    return names()


def _actor_names() -> dict[str, str]:
    """actor_aliases.yaml の id → canonical 表示名 (mtime cache 経由)。"""
    try:
        from src.cti.actor_normalizer import load_actor_aliases

        reg = load_actor_aliases()
        out: dict[str, str] = {}
        for actor in reg.actors:
            resolved = reg.by_id(reg.resolve_actor_id(actor.id)) or actor
            if resolved.canonical:
                out[actor.id.lower()] = resolved.canonical
                out[actor.id] = resolved.canonical
        return out
    except Exception as e:  # noqa: BLE001 — 辞書読込失敗でも原 ID で継続する
        _log.warning("synthesis_overall_actor_names_failed", error_type=type(e).__name__)
        return {}


def compute_inputs(
    *,
    est: Estimate,
    attrs: Mapping[str, JudgmentAttrs],
    plan: PatternPlan,
    history: tuple[WindowSnapshot, ...],
    standing: tuple[Any, ...],
    standing_total: int,
    period_label: str,
) -> OverallInputs:
    current = snapshot(
        est.judgments, attrs, period_start=est.period_start, period_end=est.period_end
    )
    return build_overall_inputs(
        plan=plan,
        current=current,
        history=history,
        standing=standing,
        standing_total=standing_total,
        period_type=est.period_type,
        period_label=period_label,
        technique_names=_technique_names(),
        actor_names=_actor_names(),
    )


async def apply_overall_assessment(
    *,
    record: StatusSynthesisRecord,
    llm: LLMClient,
    est: Estimate,
    attrs: Mapping[str, JudgmentAttrs] | None,
    repo: Any,
    period_label: str,
) -> StatusSynthesisRecord:
    """総括の旗の入口 (pipeline が総括の節を決めた直後に呼ぶ)。旗 0 は record をそのまま返す。"""
    mode = overall_mode()
    if mode == "0":
        return record
    if attrs is None:
        _log.info("synthesis_overall_assessment_skipped", reason="no_pattern_attrs", mode=mode)
        return record
    try:
        from src.synthesis.grounded.overall_history import load_history, load_standing
        from src.synthesis.grounded.pattern_render import make_plan

        plan = make_plan(est, attrs)
        history = load_history(repo, period_type=est.period_type, before=est.period_start)
        standing, total = load_standing(
            period_start=est.period_start, period_end=est.period_end, period_type=est.period_type
        )
        inp = compute_inputs(
            est=est,
            attrs=attrs,
            plan=plan,
            history=history,
            standing=standing,
            standing_total=total,
            period_label=period_label,
        )
        result = await generate_overall(
            llm=llm, inp=inp, product_id=f"{est.period_type}:{period_label}:overall"
        )
    except Exception as e:  # noqa: BLE001 — 総括の失敗は現行の節のまま
        _log.warning("synthesis_overall_assessment_failed", mode=mode, error_type=type(e).__name__)
        return record
    if mode == "shadow":
        _log_shadow(inp, result, est.period_type)
        append_shadow_row(
            est=est,
            period_label=period_label,
            model=getattr(llm, "model", ""),
            inp=inp,
            result=result,
            delivered=record,
            plan=plan,
            history_starts=tuple(h.period_start.isoformat() for h in history),
        )
        return record
    _log.info(
        "synthesis_overall_assessment",
        period_type=est.period_type,
        fields_replaced=len(result.texts.replaced),
        llm_called=result.llm_called,
    )
    return apply_to_record(
        record, result.texts, plan, structured=build_overall_structured(inp, result.texts)
    )


__all__ = [
    "FLAG_ENV",
    "SHADOW_EVENT",
    "WireOverall",
    "apply_overall_assessment",
    "apply_to_record",
    "build_overall_structured",
    "build_prompt",
    "compute_inputs",
    "generate_overall",
    "overall_mode",
]
