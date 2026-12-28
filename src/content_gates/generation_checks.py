"""AN-13 生成物ごとの不足関門 (G2・G3・G5〜G8、M13 枠組み)。"""

from __future__ import annotations

from src.content_gates.spec import CheckHit, CheckSpec
from src.cti.translation_fidelity import find_suspicious_numbers
from src.pipeline.summary_repetition import find_repetition
from src.spotlight.identifier_check import STRICT_KINDS, find_unsupported_identifiers
from src.tools.text_sanitizer import cut_repetition_tail

SPEC_RECAP_IDENTIFIER = CheckSpec(
    name="recap_identifier",
    product="digest_deep_dive",
    fields=("points",),
    failure="fabricated_id",
    compares="深掘り要点の識別子と元記事の連結",
    action="observe",
    mode_env="RECAP_IDENTIFIER_CHECK",
    where="src.digest.llm_digest:_generate_point_sections",
    checker="src.content_gates.generation_checks:recap_identifier_hits",
)

SPEC_FOCUS_NUMBER = CheckSpec(
    name="focus_number",
    product="pir_daily_focus",
    fields=("llm_summary",),
    failure="wrong_number",
    compares="PIR 日次要点の数値とプロンプトの数値",
    action="observe",
    mode_env="FOCUS_NUMBER_CHECK",
    where="src.digest.pir_daily_focus:_generate_llm_summary",
    checker="src.content_gates.generation_checks:focus_number_hits",
)

SPEC_FOCUS_REPETITION = CheckSpec(
    name="focus_repetition",
    product="pir_daily_focus",
    fields=("llm_summary",),
    failure="repetition",
    compares="PIR 日次要点の文の反復",
    action="observe",
    mode_env="FOCUS_REPETITION_CHECK",
    where="src.digest.pir_daily_focus:_generate_llm_summary",
    checker="src.content_gates.generation_checks:focus_repetition_hits",
)

SPEC_SPOTLIGHT_NUMBER = CheckSpec(
    name="spotlight_number",
    product="pir_spotlight",
    fields=("headline", "outlook", "caveats", "unknowns"),
    failure="wrong_number",
    compares="Spotlight 出力の数値とプロンプトの数値",
    action="observe",
    mode_env="SPOTLIGHT_NUMBER_CHECK",
    where="src.spotlight.generator:generate_spotlight",
    checker="src.content_gates.generation_checks:spotlight_number_hits",
)

SPEC_LEDGER_IDENTIFIER = CheckSpec(
    name="ledger_identifier",
    product="detect_claim_write",
    fields=("claim",),
    failure="fabricated_id",
    compares="台帳結論文の識別子と証拠の見出し・要約",
    action="observe",
    mode_env="LEDGER_IDENTIFIER_CHECK",
    where="src.assessment.stateful:build_estimate_stateful",
    checker="src.content_gates.generation_checks:ledger_identifier_hits",
)

SPEC_SYNTHESIS_IDENTIFIER = CheckSpec(
    name="synthesis_identifier",
    product="synthesis_narrative",
    fields=("overall", "change", "japan"),
    failure="fabricated_id",
    compares="状況総括の識別子と source_corpus の連結",
    action="observe",
    mode_env="SYNTHESIS_IDENTIFIER_CHECK",
    where="src.synthesis.grounded.overall_gates:gate_one",
    checker="src.content_gates.generation_checks:synthesis_identifier_hits",
)


def recap_identifier_hits(
    point_text: str,
    source_text: str,
    *,
    field_name: str = "points",
) -> list[CheckHit]:
    """G2: 深掘り要点に含まれる識別子のうち元記事に無いものを検出する。"""
    if not point_text:
        return []
    unsupported = find_unsupported_identifiers(point_text, source_text, kinds=STRICT_KINDS)
    if not unsupported:
        return []
    return [
        CheckHit(
            field_name=field_name,
            rule="unsupported_identifier",
            before=point_text,
            after=None,
            detail=f"n={len(unsupported)} first={unsupported[0].raw[:40]}",
        )
    ]


def focus_number_hits(prompt: str, text: str) -> list[CheckHit]:
    """G3: PIR 日次要点に含まれる数値のうちプロンプトに無い疑わしいものを検出する。"""
    if not text:
        return []
    flags = find_suspicious_numbers(prompt, text)
    if not flags:
        return []
    return [
        CheckHit(
            field_name="llm_summary",
            rule="suspicious_number",
            before=text,
            after=None,
            detail=f"n={len(flags)} first={flags[0].broken[:30]}",
        )
    ]


def focus_repetition_hits(text: str) -> list[CheckHit]:
    """G5: PIR 日次要点内の反復を検出し、切り詰め後の文を after に載せる。"""
    if not text:
        return []
    match = find_repetition(text)
    if match is None:
        return []
    after = cut_repetition_tail(text)
    return [
        CheckHit(
            field_name="llm_summary",
            rule="sentence_repetition",
            before=text,
            after=after,
            detail=(
                f"count={match.count} chars={match.sentence_chars} len={len(text)}->{len(after)}"
            ),
        )
    ]


def spotlight_number_hits(prompt: str, generated_text: str) -> list[CheckHit]:
    """G6: Spotlight 出力に含まれる数値のうちプロンプトに無い疑わしいものを検出する。"""
    if not generated_text:
        return []
    flags = find_suspicious_numbers(prompt, generated_text)
    if not flags:
        return []
    return [
        CheckHit(
            field_name="generated_text",
            rule="suspicious_number",
            before=generated_text,
            after=None,
            detail=f"n={len(flags)} first={flags[0].broken[:30]}",
        )
    ]


def ledger_identifier_hits(claim: str, evidence_text: str) -> list[CheckHit]:
    """G7: 台帳結論文の識別子のうち証拠の見出し・要約に無いものを検出する。"""
    if not claim or not evidence_text:
        return []
    unsupported = find_unsupported_identifiers(claim, evidence_text, kinds=STRICT_KINDS)
    if not unsupported:
        return []
    return [
        CheckHit(
            field_name="claim",
            rule="unsupported_identifier",
            before=claim,
            after=None,
            detail=f"n={len(unsupported)} first={unsupported[0].raw[:40]}",
        )
    ]


def synthesis_identifier_hits(
    text: str,
    corpus_text: str,
    *,
    field_name: str = "overall",
) -> list[CheckHit]:
    """G8: 状況総括の識別子のうち source_corpus に無いものを検出する。"""
    if not text or not corpus_text:
        return []
    unsupported = find_unsupported_identifiers(text, corpus_text, kinds=STRICT_KINDS)
    if not unsupported:
        return []
    return [
        CheckHit(
            field_name=field_name,
            rule="unsupported_identifier",
            before=text,
            after=None,
            detail=f"n={len(unsupported)} first={unsupported[0].raw[:40]}",
        )
    ]
