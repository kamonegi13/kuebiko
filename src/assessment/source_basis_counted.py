"""出典基盤 (source_basis) を厳格な行だけで数える。

台帳の確度 (``final_confidence``) の上限 ``source_basis`` は、評価に数える行
(非 weak ∧ 評価済み ∧ supports/contradicts) と今回の新着 (評価の前) だけで決める
(docs/replay_prereg/ledger_assign_polarity_1128.md §4 (c)・§5)。
計算に失敗したときだけ全行 (``old_sb``) に倒す (台帳の改訂を止めない)。
"""

from __future__ import annotations

from typing import Any

from src.cti.source_basis import SourceBasis, compute_source_basis
from src.logging_config import get_logger
from src.synthesis.grounded.estimate import final_confidence

_log = get_logger(__name__)


def resolve_source_basis_confidence(
    *,
    repo: Any,
    store: Any,
    situation_id: str | None,
    basis_ids: list[str],
    new_aids: list[str],
    kev_set: frozenset[str] | None,
    analysis: Any,
) -> tuple[SourceBasis, Any, str]:
    """(source_basis, 最終の確度, 理由)。厳格な行 (+ 新着) で計算し、失敗時のみ全行に倒す。"""
    try:
        strict = store.counted_evidence_ids(situation_id) if situation_id else set()
        strict_ids = list({*strict, *new_aids})
        new_sb = compute_source_basis(repo, strict_ids, kev_set=kev_set)
        new_conf, new_reason = final_confidence(
            analysis.llm_confidence,
            new_sb.confidence,
            analysis.leading_hypothesis,
            analysis.evidence,
        )
        return new_sb, new_conf, new_reason
    except Exception as e:  # noqa: BLE001 — 取得・計算の失敗で台帳の改訂を止めない
        _log.warning("source_basis_counted_failed", error=str(e))
        old_sb = compute_source_basis(repo, basis_ids, kev_set=kev_set)
        old_conf, old_reason = final_confidence(
            analysis.llm_confidence,
            old_sb.confidence,
            analysis.leading_hypothesis,
            analysis.evidence,
        )
        return old_sb, old_conf, old_reason
