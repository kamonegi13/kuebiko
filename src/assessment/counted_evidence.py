"""台帳の「数える根拠」の厳格な定義 (2026-11-28)。

評価に使われていない行 (neutral・未引用の割当・weak) が、常設の問いの確度の上限 (日本の直接の根拠)・
posture カードの件数・近さの内訳に数えられていた (本番の標本の適合率: 全行 51.7% / 評価に使われた
supports・contradicts の行 96%、docs/replay_prereg/ledger_assign_polarity_1128.md)。

- 確度の上限 (``standing.has_jp_direct_evidence``) は常に厳格な行だけで判定する (旗なし)
- カードは「評価に使った根拠 N (厳格) / 割り当てた記事 M (非 weak 全行)」の両方を出す

SQL 断片の SSoT は ``situation_store_marks.COUNTED_EVIDENCE_TEMPLATE`` / ``NOT_WEAK``。
"""

from __future__ import annotations

from src.assessment.situation_store_marks import COUNTED_EVIDENCE_TEMPLATE, NOT_WEAK


def counted_evidence_clause(alias: str = "") -> str:
    """厳格な行 (非 weak ∧ 評価済み ∧ supports/contradicts) の WHERE 断片。"""
    return COUNTED_EVIDENCE_TEMPLATE.format(a=f"{alias}." if alias else "")


def assigned_evidence_clause(alias: str = "") -> str:
    """割り当てた行 (非 weak の全行) の WHERE 断片。"""
    return f"{alias}.{NOT_WEAK}" if alias else NOT_WEAK
