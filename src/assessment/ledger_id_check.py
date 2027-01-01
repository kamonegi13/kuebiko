"""台帳書込時の一次テキスト識別子検査オーケストレータ (Phase 2 Commit 2 / AN-13 G7)。

``stateful.py`` の ``opened`` / ``updated`` 双方から呼ばれ、M6・M7・M9・R4 の完全状態遷移を
1 箇所で実装する。対象テキストに STRICT_KINDS 識別子が無い場合は DB クエリを発行しない。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, cast

from src.content_gates.generation_checks import (
    SPEC_LEDGER_IDENTIFIER,
    LedgerIdentifierResult,
    evaluate_ledger_identifiers,
    extract_strict_identifiers,
)
from src.content_gates.record import record_failure, record_hits
from src.content_gates.spec import check_mode
from src.logging_config import get_logger

if TYPE_CHECKING:
    from src.assessment.situation_store import RevisionRow, SituationStore
    from src.storage.run_history import RunHistoryRepository
    from src.synthesis.grounded.estimate import KeyJudgment

_log = get_logger(__name__)


@dataclass(frozen=True)
class LedgerIdWriteOutcome:
    """台帳書込前の識別子検査結果。"""

    judgment: KeyJudgment
    note: str = ""
    hold_write: bool = False  # True なら opened / updated の DB 書込を保留する
    suppress_title_update: bool = False  # True なら title_follows_claim を抑止
    force_no_change: bool = False  # True なら改訂単位で前回状態へ安全縮退 (M7)
    result: LedgerIdentifierResult | None = None


def _log_non_supported(
    *,
    sid: str,
    phase: str,
    res: LedgerIdentifierResult,
) -> None:
    if res.status == "supported_via_weak":
        _log.info("ledger_identifier_supported_via_weak", situation_id=sid, phase=phase)
    elif res.status in ("unverifiable", "unsupported_cited"):
        _log.info(
            "ledger_identifier_unresolved_observation",
            situation_id=sid,
            phase=phase,
            status=res.status,
            unresolved_ids=list(res.unresolved_ids),
            missing_cited=len(res.missing_cited_ids),
            missing_history=len(res.missing_history_ids),
            near_miss=[f"{a}~{b}" for a, b in res.near_miss_pairs],
        )


def evaluate_open_identifiers(
    *,
    j: KeyJudgment,
    repo: RunHistoryRepository,
    ref_id: str,
) -> LedgerIdWriteOutcome:
    """新規開設 (opened) 直前に claim (= 新規 title) の識別子を一次テキストで検査する (R4)。"""
    mode = check_mode(SPEC_LEDGER_IDENTIFIER)
    if mode == "0" or not j.claim:
        return LedgerIdWriteOutcome(judgment=j)
    if not extract_strict_identifiers(j.claim):
        return LedgerIdWriteOutcome(judgment=j)
    try:
        cited_ids = [e.article_id for e in j.evidence]
        raw_texts = repo.get_article_raw_grounding_texts(cited_ids)
        res = evaluate_ledger_identifiers(
            j.claim,
            cited_ids=cited_ids,
            strong_hist_ids=(),
            weak_hist_ids=(),
            raw_texts=raw_texts,
            field_name="title",
        )
        _log_non_supported(sid=ref_id, phase="opened", res=res)
        if res.hits:
            record_hits(
                SPEC_LEDGER_IDENTIFIER,
                ref_id,
                list(res.hits),
                applied=mode == "1" and res.status == "unsupported",
            )
        if mode == "1" and res.status == "unsupported":
            _log.warning(
                "ledger_identifier_open_held",
                ref_id=ref_id,
                unresolved_ids=list(res.unresolved_ids),
            )
            return LedgerIdWriteOutcome(
                judgment=j,
                note="根拠外識別子を検知し新規開設を保留",
                hold_write=True,
                result=res,
            )
        return LedgerIdWriteOutcome(judgment=j, result=res)
    except Exception as exc:  # noqa: BLE001 — M13: 検査器例外で生成を止めない
        record_failure(SPEC_LEDGER_IDENTIFIER, exc)
        return LedgerIdWriteOutcome(judgment=j)


def evaluate_update_identifiers(
    *,
    sid: str,
    j: KeyJudgment,
    prev: RevisionRow,
    candidate_title: str,
    repo: RunHistoryRepository,
    store: SituationStore,
) -> LedgerIdWriteOutcome:
    """更新 (updated) 時の guard_claim 後に claim・title を 3 層一次テキストで検査する (M7/R4)。"""
    mode = check_mode(SPEC_LEDGER_IDENTIFIER)
    if mode == "0" or not (j.claim or candidate_title):
        return LedgerIdWriteOutcome(judgment=j)
    combined_target = (
        j.claim
        if not candidate_title or candidate_title == j.claim
        else f"{j.claim}\n{candidate_title}"
    )
    if not extract_strict_identifiers(combined_target):
        return LedgerIdWriteOutcome(judgment=j)
    try:
        cited_ids: Sequence[str] = [e.article_id for e in j.evidence]
        strong_hist, weak_hist = store.counted_evidence_ids_by_strength(sid)
        all_ids = list(dict.fromkeys([*cited_ids, *strong_hist, *weak_hist]))
        raw_texts = repo.get_article_raw_grounding_texts(all_ids)
        res = evaluate_ledger_identifiers(
            combined_target,
            cited_ids=cited_ids,
            strong_hist_ids=tuple(strong_hist),
            weak_hist_ids=tuple(weak_hist),
            raw_texts=raw_texts,
            field_name="claim",
        )
        _log_non_supported(sid=sid, phase="updated", res=res)
        if res.status != "unsupported":
            if res.hits:
                record_hits(SPEC_LEDGER_IDENTIFIER, sid, list(res.hits), applied=False)
            return LedgerIdWriteOutcome(judgment=j, result=res)

        # new が unsupported → prev.claim も同一 3 層証拠集合で評価 (R4)
        prev_res = (
            evaluate_ledger_identifiers(
                prev.claim,
                cited_ids=cited_ids,
                strong_hist_ids=tuple(strong_hist),
                weak_hist_ids=tuple(weak_hist),
                raw_texts=raw_texts,
                field_name="claim",
            )
            if prev.claim
            else LedgerIdentifierResult("unverifiable", (), (), (), (), ())
        )
        if mode != "1":
            record_hits(SPEC_LEDGER_IDENTIFIER, sid, list(res.hits), applied=False)
            if prev_res.status != "supported":
                _log.info(
                    "ledger_identifier_prev_not_cleanly_supported",
                    situation_id=sid,
                    prev_status=prev_res.status,
                )
            return LedgerIdWriteOutcome(judgment=j, result=res)

        # mode == "1"
        record_hits(SPEC_LEDGER_IDENTIFIER, sid, list(res.hits), applied=True)
        if prev_res.status == "supported":
            # 改訂単位で安全縮退 (スコアと結論文の不整合防止 — M7)
            prev_conf: Literal["high", "moderate", "low"] = (
                cast(Literal["high", "moderate", "low"], prev.confidence)
                if prev.confidence in ("high", "moderate", "low")
                else j.confidence
            )
            reverted_j = replace(
                j,
                claim=prev.claim,
                leading_hypothesis=prev.leading_hypothesis,
                confidence=prev_conf,
            )
            return LedgerIdWriteOutcome(
                judgment=reverted_j,
                note="根拠外識別子を検知し前回判定へ縮退",
                suppress_title_update=True,
                force_no_change=True,
                result=res,
            )

        # prev が supported 以外 (weak/unsupported_cited/unsupported/unverifiable)
        # → 汚染循環・弱根拠戻しを防ぎ、改訂を保留する (M7/R4)
        _log.warning(
            "ledger_identifier_revision_held",
            situation_id=sid,
            prev_status=prev_res.status,
            unresolved_ids=list(res.unresolved_ids),
            near_miss=[f"{a}~{b}" for a, b in res.near_miss_pairs],
        )
        return LedgerIdWriteOutcome(
            judgment=j,
            note="根拠外識別子を検知し改訂を保留",
            hold_write=True,
            result=res,
        )
    except Exception as exc:  # noqa: BLE001 — M13: 検査器例外で生成を止めない
        record_failure(SPEC_LEDGER_IDENTIFIER, exc)
        return LedgerIdWriteOutcome(judgment=j)


__all__ = [
    "LedgerIdWriteOutcome",
    "evaluate_open_identifiers",
    "evaluate_update_identifiers",
]
