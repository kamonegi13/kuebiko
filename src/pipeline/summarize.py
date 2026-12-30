"""記事要約の唯一の関門 (M8 / LM-02 / LM-01b)。

通常記事・取得拒否記事・再試行のすべてを ``summarize_article`` の 1 本の経路に通す。
上限・暴走・繰り返し・メタ文除去・形状ログ (数値のみ) の順序をここで固定する。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from src.logging_config import get_logger
from src.pipeline.summary import SummaryEvidenceOutput, SummaryOutput, summary_schema_for
from src.pipeline.summary_meta import find_meta_sentences, strip_meta_sentences
from src.pipeline.summary_repetition import RETRY_TEMPERATURE_DELTA, guard_summary_repetition
from src.pipeline.summary_runaway import repair, runaway_reasons
from src.tools.llm_client import DEFAULT_TEMPERATURE, LLMClient, LLMStructuredOutputError
from src.tools.llm_truncation import watch_truncation
from src.tools.model_registry import summary_caps_for
from src.tools.provenance import budget_scope, measure_prompt_budget, prompt_scope

_log = get_logger(__name__)

SUMMARIZER_TEMPLATE = "briefing/summarizer.j2"
SUMMARIZER_RUBRIC_KEY = "summarizer_rubric"


@dataclass(frozen=True)
class SummarizeResult:
    """記事要約 1 件分の結果と観測情報。"""

    summary: SummaryOutput
    cap_hit: bool  # 採用した出力の時点で上限に当たったか
    attempts: int  # 生成した回数 (1〜3)


def log_summary_output_shape(
    summary: SummaryOutput,
    *,
    article_id: str | None,
    model: str,
    denied: bool,
    attempts: int,
    cap_hit: bool,
    max_tokens: int,
    raw_chars: int = 0,
    ws_chars: int = 0,
) -> dict[str, object]:
    """LM-01: 要約出力の形を数値と列挙だけでログに出す (本文・文言は一切出さない)。"""
    if raw_chars > 0:
        effective_raw = raw_chars
        effective_ws = ws_chars
    else:
        dumped = summary.model_dump_json()
        effective_raw = len(dumped)
        effective_ws = sum(1 for ch in dumped if ch.isspace())
    ws_ratio = round(effective_ws / max(effective_raw, 1), 4)

    if isinstance(summary, SummaryEvidenceOutput):
        ev = summary.mitre_evidence
        n_mitre_ev = len(ev)
        len_mitre_ev = sum(len(json.dumps(e.model_dump(), ensure_ascii=False)) for e in ev)
    else:
        n_mitre_ev = 0
        len_mitre_ev = 0

    fields: dict[str, object] = {
        "article_id": article_id or "",
        "model": model,
        "denied": denied,
        "attempts": attempts,
        "cap_hit": cap_hit,
        "max_tokens": max_tokens,
        "raw_chars": effective_raw,
        "ws_ratio": ws_ratio,
        "len_title_ja": len(summary.title_ja or ""),
        "len_bluf": len(summary.bluf or ""),
        "len_summary": len(summary.summary or ""),
        "len_analyst_note": len(summary.analyst_note or ""),
        "len_remediation": len(summary.remediation or ""),
        "n_iocs": len(summary.iocs or []),
        "n_mitre": len(summary.mitre_techniques or []),
        "n_malware": len(summary.malware_families or []),
        "n_tools": len(summary.tools or []),
        "n_victim_orgs": len(summary.victim_orgs or []),
        "n_countries": len(summary.involved_countries or []) + (1 if summary.victim_country else 0),
        "n_pmesii": len(summary.pmesii_axes or []),
        "n_mitre_evidence": n_mitre_ev,
        "len_mitre_evidence": len_mitre_ev,
        "len_routing_flags": len(json.dumps(summary.routing_flags or {}, ensure_ascii=False)),
        "len_diamond": len(json.dumps(summary.diamond or {}, ensure_ascii=False)),
    }
    _log.info("summary_output_shape", **fields)
    return fields


def guard_meta_sentences(summary: SummaryOutput, *, article_id: str | None) -> SummaryOutput:
    """重要度の理由づけ (メタ文) を要約・BLUF から決定論で削る (常時 ON)。"""
    found = {k: len(find_meta_sentences(getattr(summary, k) or "")) for k in ("summary", "bluf")}
    if not any(found.values()):
        return summary
    _log.info("summary_meta_sentence", article_id=article_id or "", **found)
    update = {k: strip_meta_sentences(getattr(summary, k)) for k, n in found.items() if n}
    return summary.model_copy(update=update)


async def summarize_article(
    llm: LLMClient,
    prompt: str,
    *,
    denied: bool,
    think: bool,
    article_id: str | None,
    url: str,
) -> SummarizeResult:
    """記事 1 件を要約する唯一の関門 (通常・取得拒否共通)。

    順序:
    1. モデル別上限 (``summary_caps_for``) と schema を決める。
    2. ``prompt_scope`` + ``watch_truncation`` の中で初回生成。
    3. 暴走または上限到達 (``cap_hit``) なら温度を上げて 1 回だけ作り直す。
    4. 作り直しても暴走/上限到達なら ``repair``。2 回目が構造化失敗なら 1 回目を ``repair``。
    5. ``guard_summary_repetition`` (手順 3 で作り直していれば切り詰めのみ、最大 3 回保証)。
    6. ``guard_meta_sentences`` でメタ文を除去。
    7. ``summary_output_shape`` を数値のみでログ出力。
    """
    model = str(getattr(llm, "model", "") or "")
    caps = summary_caps_for(model)
    schema = SummaryOutput if denied else summary_schema_for(model)
    max_tokens = caps.denied if denied else caps.normal

    attempts = 0
    cap_hit = False
    raw_chars = 0
    ws_chars = 0
    retried_in_step3 = False

    with (
        prompt_scope(SUMMARIZER_TEMPLATE, SUMMARIZER_RUBRIC_KEY),
        budget_scope(measure_prompt_budget("article_summary", len(prompt))),
    ):
        with watch_truncation() as probe1:
            attempts += 1
            first: SummaryOutput = await llm.generate_structured(
                prompt, schema=schema, think=think, max_tokens=max_tokens
            )
        cap_hit = probe1.truncated
        raw_chars = probe1.output_chars
        ws_chars = probe1.whitespace_chars

        reasons = runaway_reasons(first)
        if reasons or probe1.truncated:
            retried_in_step3 = True
            retry_reasons = [*reasons, "cap_hit"] if probe1.truncated else list(reasons)
            _log.warning(
                "summary_runaway_retry",
                url=url,
                reasons=retry_reasons,
                model=model,
                denied=denied,
            )
            try:
                with watch_truncation() as probe2:
                    attempts += 1
                    retried: SummaryOutput = await llm.generate_structured(
                        prompt,
                        schema=schema,
                        think=think,
                        max_tokens=max_tokens,
                        temperature=DEFAULT_TEMPERATURE + RETRY_TEMPERATURE_DELTA,
                    )
            except LLMStructuredOutputError:
                _log.warning(
                    "summary_runaway_repaired",
                    url=url,
                    reasons=[*retry_reasons, "retry_parse_failed"],
                )
                summary = repair(first)
                if cap_hit:
                    _log.warning(
                        "summary_cap_hit_used",
                        article_id=article_id,
                        denied=denied,
                        max_tokens=max_tokens,
                    )
            else:
                still = runaway_reasons(retried)
                cap_hit = probe2.truncated
                if probe2.output_chars > 0:
                    raw_chars = probe2.output_chars
                    ws_chars = probe2.whitespace_chars
                if still or probe2.truncated:
                    repair_reasons = [*still, "cap_hit"] if probe2.truncated else list(still)
                    _log.warning("summary_runaway_repaired", url=url, reasons=repair_reasons)
                    summary = repair(retried)
                else:
                    summary = retried
                if cap_hit:
                    _log.warning(
                        "summary_cap_hit_used",
                        article_id=article_id,
                        denied=denied,
                        max_tokens=max_tokens,
                    )
        else:
            summary = first

        async def _regenerate_for_repetition(temperature: float) -> SummaryOutput:
            nonlocal attempts, cap_hit, raw_chars, ws_chars
            with (
                prompt_scope(SUMMARIZER_TEMPLATE, SUMMARIZER_RUBRIC_KEY),
                watch_truncation() as probe3,
            ):
                attempts += 1
                out: SummaryOutput = await llm.generate_structured(
                    prompt,
                    schema=schema,
                    think=think,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
            cap_hit = probe3.truncated
            if probe3.output_chars > 0:
                raw_chars = probe3.output_chars
                ws_chars = probe3.whitespace_chars
            return out

        summary = await guard_summary_repetition(
            summary,
            None if retried_in_step3 else _regenerate_for_repetition,
            base_temperature=DEFAULT_TEMPERATURE,
            article_id=article_id,
            model=model,
        )

    summary = guard_meta_sentences(summary, article_id=article_id)
    log_summary_output_shape(
        summary,
        article_id=article_id,
        model=model,
        denied=denied,
        attempts=attempts,
        cap_hit=cap_hit,
        max_tokens=max_tokens,
        raw_chars=raw_chars,
        ws_chars=ws_chars,
    )
    return SummarizeResult(summary=summary, cap_hit=cap_hit, attempts=attempts)
