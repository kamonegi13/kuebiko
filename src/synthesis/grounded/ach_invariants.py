"""ACH の累計集計の整合検査 (純関数、C5、2026-12-17)。

増分 ACH は前回の集計 (仮説ごとの consistent / inconsistent) に今回の証拠を足した累計を
**モデルが毎回自分で書く**。本番 (``incremental.py``) は ``max(0, n)`` で採るだけで、
前回との単調性・証拠数との整合を見ない (docs/design/s27_upstream_first_plan_1217.md §3)。
ここは「モデルの算術の誤りをモデルと独立に見つける」検査で、依存を持たない純関数に
してあるので、本番の shadow と教師の関門の両方から同じ形で呼べる。

検出する型 (``AchViolation.kind``):

- ``decrease``: 前回にある仮説の consistent / inconsistent が前回より減った (件数 = 仮説数)
- ``stationary_with_evidence``: supports / contradicts の証拠があるのに全仮説が据え置き (1)
- ``increment_exceeds_evidence``: 1 仮説の増分 (consistent + inconsistent) が今回の証拠数を
  超えた (件数 = 仮説数)
- ``unknown_hypothesis_nonzero``: 前回に無い仮説が 0/0 以外で出た (前回の集計が空なら見ない)
- ``leading_not_max``: leading が (consistent − inconsistent) の最大でない (1)

⚠ polarity は claim に対する票で仮説ごとの票ではないため、「leading の増分 < supports の
件数」は検査にしない (1d_code_owned_fields.md §2 で無効と確認済み)。neutral だけの証拠での
増加も誤りとは言えないので数えない。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

#: 検出する型の名前 (ログ・教師の関門の SSoT)
KIND_DECREASE = "decrease"
KIND_STATIONARY = "stationary_with_evidence"
KIND_EXCEEDS = "increment_exceeds_evidence"
KIND_UNKNOWN_HYPOTHESIS = "unknown_hypothesis_nonzero"
KIND_LEADING_NOT_MAX = "leading_not_max"

_DIRECTIONAL_POLARITIES = frozenset({"supports", "contradicts"})

#: (仮説 id, consistent, inconsistent)
Counts = tuple[str, int, int]


@dataclass(frozen=True)
class AchViolation:
    """検出した型と件数 (本文を持たない)。"""

    kind: str
    count: int


def _as_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return 0
    try:
        return int(value)
    except ValueError:
        return 0


def prior_counts(prior_hypotheses: Sequence[Mapping[str, object]]) -> dict[str, tuple[int, int]]:
    """前回の集計 (``PriorJudgmentView.hypotheses``) を {仮説: (c, i)} に直す。"""
    out: dict[str, tuple[int, int]] = {}
    for h in prior_hypotheses:
        name = str(h.get("hypothesis", "")).strip()
        if name:
            out[name] = (_as_int(h.get("consistent")), _as_int(h.get("inconsistent")))
    return out


def check_ach_counts(
    prior_hypotheses: Sequence[Mapping[str, object]],
    new_hypotheses: Sequence[Counts],
    evidence_polarities: Sequence[str],
    leading: str,
) -> tuple[AchViolation, ...]:
    """前回の集計・今回の累計・今回の証拠の polarity から不整合の型を返す (純関数)。

    前回の集計が空 (初回) のときは前回との比較の型を見ず、leading の整合だけを見る。
    """
    prior = prior_counts(prior_hypotheses)
    n_evidence = len(evidence_polarities)
    has_directional = any(p in _DIRECTIONAL_POLARITIES for p in evidence_polarities)
    found: list[AchViolation] = []

    if prior:
        deltas: dict[str, tuple[int, int]] = {}
        unknown = 0
        for name, c, i in new_hypotheses:
            if name not in prior:
                unknown += int(c != 0 or i != 0)
                continue
            pc, pi = prior[name]
            deltas[name] = (c - pc, i - pi)
        decreased = sum(1 for dc, di in deltas.values() if dc < 0 or di < 0)
        exceeded = sum(1 for dc, di in deltas.values() if dc + di > n_evidence)
        if decreased:
            found.append(AchViolation(KIND_DECREASE, decreased))
        if has_directional and deltas and all(dc == 0 and di == 0 for dc, di in deltas.values()):
            found.append(AchViolation(KIND_STATIONARY, 1))
        if exceeded:
            found.append(AchViolation(KIND_EXCEEDS, exceeded))
        if unknown:
            found.append(AchViolation(KIND_UNKNOWN_HYPOTHESIS, unknown))

    scores = {name: c - i for name, c, i in new_hypotheses}
    if leading in scores and scores[leading] < max(scores.values()):
        found.append(AchViolation(KIND_LEADING_NOT_MAX, 1))
    return tuple(found)


__all__ = [
    "KIND_DECREASE",
    "KIND_EXCEEDS",
    "KIND_LEADING_NOT_MAX",
    "KIND_STATIONARY",
    "KIND_UNKNOWN_HYPOTHESIS",
    "AchViolation",
    "Counts",
    "check_ach_counts",
    "prior_counts",
]
