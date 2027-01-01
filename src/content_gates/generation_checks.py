"""AN-13 生成物ごとの不足関門 (G2・G3・G5〜G8、M13 枠組み)。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from src.content_gates.spec import CheckHit, CheckSpec
from src.cti.translation_fidelity import find_suspicious_numbers
from src.pipeline.summary_repetition import find_repetition
from src.spotlight.identifier_check import STRICT_KINDS, find_unsupported_identifiers
from src.tools.identifier_match import Identifier, extract_identifiers
from src.tools.text_sanitizer import cut_repetition_tail

if TYPE_CHECKING:
    from src.storage.raw_grounding import RawGroundingText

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
    fields=("claim", "title"),
    failure="fabricated_id",
    compares="台帳結論文・タイトルの識別子と全証拠記事の一次テキスト (original_title・生本文)",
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


LedgerIdStatus = Literal[
    "supported",
    "supported_via_weak",
    "unsupported",
    "unsupported_cited",
    "unverifiable",
]


@dataclass(frozen=True)
class LedgerIdentifierResult:
    """台帳結論文・タイトルの一次テキスト接地判定結果 (M6/M9/R4)。"""

    status: LedgerIdStatus
    unresolved_ids: tuple[str, ...]
    hits: tuple[CheckHit, ...]
    missing_cited_ids: tuple[str, ...]
    missing_history_ids: tuple[str, ...]
    near_miss_pairs: tuple[tuple[str, str], ...]


def extract_strict_identifiers(text: str) -> tuple[Identifier, ...]:
    """テキストから STRICT_KINDS に属する識別子のみ抽出する (DB 照会前の高速短絡用)。"""
    if not text:
        return ()
    return tuple(i for i in extract_identifiers(text) if i.kind in STRICT_KINDS)


def _edit_distance_is_one(a: str, b: str) -> bool:
    """2 文字列のレーベンシュタイン距離が厳密に 1 か (1 桁誤り等の高疑義検出)。"""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) == 1
    short, long = (a, b) if len(a) < len(b) else (b, a)
    i = j = diffs = 0
    while i < len(short) and j < len(long):
        if short[i] == long[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


def _find_near_miss_pairs(
    unresolved: Sequence[Identifier], source_text: str
) -> tuple[tuple[str, str], ...]:
    """未支持識別子と一次テキスト内の同 kind 識別子との 1 文字違いペアを抽出する。"""
    if not unresolved or not source_text:
        return ()
    source_idents = [i for i in extract_identifiers(source_text) if i.kind in STRICT_KINDS]
    if not source_idents:
        return ()
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for u in unresolved:
        for s in source_idents:
            if u.kind == s.kind and _edit_distance_is_one(u.normalized, s.normalized):
                key = (u.raw, s.raw)
                if key not in seen:
                    seen.add(key)
                    pairs.append(key)
    return tuple(pairs)


def _combine_raw(ids: Sequence[str], raw_texts: Mapping[str, RawGroundingText]) -> str:
    return "\n".join(raw_texts[aid].combined() for aid in ids if aid in raw_texts)


def evaluate_ledger_identifiers(
    text: str,
    *,
    cited_ids: Sequence[str],
    strong_hist_ids: Sequence[str],
    weak_hist_ids: Sequence[str],
    raw_texts: Mapping[str, RawGroundingText],
    field_name: str = "claim",
) -> LedgerIdentifierResult:
    """台帳結論文・タイトルの識別子を 3 層一次テキストで段階照合する (M6/M9/R4)。"""
    strict_ids = extract_strict_identifiers(text)
    if not strict_ids:
        return LedgerIdentifierResult("supported", (), (), (), (), ())

    cited_uniq = tuple(dict.fromkeys(cited_ids))
    cited_set = set(cited_uniq)
    strong_uniq = tuple(dict.fromkeys(aid for aid in strong_hist_ids if aid not in cited_set))
    strong_set = set(strong_uniq)
    weak_uniq = tuple(
        dict.fromkeys(
            aid for aid in weak_hist_ids if aid not in cited_set and aid not in strong_set
        )
    )

    primary_src = _combine_raw((*cited_uniq, *strong_uniq), raw_texts)
    unsup_primary = find_unsupported_identifiers(text, primary_src, kinds=STRICT_KINDS)
    if not unsup_primary:
        return LedgerIdentifierResult("supported", (), (), (), (), ())

    all_src = f"{primary_src}\n{_combine_raw(weak_uniq, raw_texts)}" if weak_uniq else primary_src
    unsup_all = find_unsupported_identifiers(text, all_src, kinds=STRICT_KINDS)
    if not unsup_all:
        return LedgerIdentifierResult("supported_via_weak", (), (), (), (), ())

    unresolved_raw = tuple(dict.fromkeys(i.raw for i in unsup_all))
    near_miss = _find_near_miss_pairs(unsup_all, all_src)
    missing_cited = tuple(
        aid for aid in cited_uniq if aid not in raw_texts or not raw_texts[aid].has_body
    )
    missing_hist = tuple(
        aid for aid in strong_uniq if aid not in raw_texts or not raw_texts[aid].has_body
    )

    detail = f"n={len(unresolved_raw)} first={unresolved_raw[0][:40]}"
    if near_miss:
        detail = f"{detail} near_miss={near_miss[0][0]}~{near_miss[0][1]}"
    hit = CheckHit(
        field_name=field_name,
        rule="unsupported_identifier",
        before=text,
        after=None,
        detail=detail,
    )

    if not cited_uniq or missing_cited:
        return LedgerIdentifierResult(
            "unverifiable", unresolved_raw, (), missing_cited, missing_hist, near_miss
        )
    if missing_hist:
        return LedgerIdentifierResult(
            "unsupported_cited", unresolved_raw, (hit,), (), missing_hist, near_miss
        )
    return LedgerIdentifierResult("unsupported", unresolved_raw, (hit,), (), (), near_miss)


def ledger_identifier_hits(claim: str, evidence_text: str) -> list[CheckHit]:
    """G7: 台帳結論文の識別子のうち一次証拠テキストに無いものを検出する。"""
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
