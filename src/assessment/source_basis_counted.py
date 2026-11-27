"""出典基盤 (source_basis) を厳格な行だけで数える旗 ``SOURCE_BASIS_COUNTED`` (2026-11-28)。

台帳の確度 (``final_confidence``) の上限 ``source_basis`` は、非 weak の全行
(neutral・未評価の割当込み) の記事の出典から決まる。評価に数える行 (非 weak ∧ 評価済み ∧ supports/contradicts) だけにすると
確度の上限が下がる向きに動く (docs/replay_prereg/ledger_assign_polarity_1128.md §4 (c)・§5)。

- ``0`` (コードの既定): 従来どおり (全行)。
- ``shadow``: 従来の値を使い、厳格な行だけで計算した source_basis と最終の確度を並べてログ
  ``source_basis_counted_shadow`` (状況 id・水準・確度・件数のみ。本文なし) に出す。出力は不変。
- ``1``: 厳格な行 (+ 今回の新着) で source_basis を決める。

新着 (今回読む記事) は評価の前なので厳格な側にも足す。
"""

from __future__ import annotations

import os
from typing import Any

from src.cti.source_basis import SourceBasis, compute_source_basis
from src.logging_config import get_logger
from src.synthesis.grounded.estimate import final_confidence

_log = get_logger(__name__)

MODE_OFF = "0"
MODE_SHADOW = "shadow"
MODE_ON = "1"


def source_basis_counted_mode() -> str:
    """``SOURCE_BASIS_COUNTED`` の値 (未知の値は 0 に倒す)。"""
    raw = os.environ.get("SOURCE_BASIS_COUNTED", MODE_OFF).strip().lower()
    return raw if raw in (MODE_SHADOW, MODE_ON) else MODE_OFF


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
    """(source_basis, 最終の確度, 理由)。旗 0 / shadow は従来 (全行) の値を返す。"""
    old_sb = compute_source_basis(repo, basis_ids, kev_set=kev_set)
    old_conf, old_reason = final_confidence(
        analysis.llm_confidence, old_sb.confidence, analysis.leading_hypothesis, analysis.evidence
    )
    mode = source_basis_counted_mode()
    if mode == MODE_OFF:
        return old_sb, old_conf, old_reason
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
    except Exception as e:  # noqa: BLE001 — 旗の経路の失敗で台帳の改訂を止めない
        _log.warning("source_basis_counted_failed", error=str(e))
        return old_sb, old_conf, old_reason
    _log.info(
        "source_basis_counted_shadow",
        mode=mode,
        situation_id=situation_id,
        old_basis=old_sb.confidence,
        new_basis=new_sb.confidence,
        old_confidence=old_conf,
        new_confidence=new_conf,
        old_sources=old_sb.source_count,
        new_sources=new_sb.source_count,
        all_rows=len(basis_ids),
        counted_rows=len(strict_ids),
    )
    if mode == MODE_ON:
        return new_sb, new_conf, new_reason
    return old_sb, old_conf, old_reason
