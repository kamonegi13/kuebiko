"""ACH の累計集計の整合検査の影の記録 (``ACH_COUNT_INVARIANT``、C5、2026-12-17)。

``synthesis.grounded.ach_invariants`` の純関数を台帳の増分評価の直後に当て、不整合の型と
件数だけをログ ``ach_count_invariant_shadow`` に残す (本文なし)。**出力は変えない**。
旗は ``0`` (既定、何もしない) / ``shadow``。例外は握って評価を止めない。
"""

from __future__ import annotations

from src.logging_config import get_logger
from src.synthesis.grounded.ach_invariants import check_ach_counts
from src.synthesis.grounded.incremental import IncrementalAnalysis, PriorJudgmentView
from src.tools import env

ACH_COUNT_INVARIANT_ENV = "ACH_COUNT_INVARIANT"
EVENT_NAME = "ach_count_invariant_shadow"

_log = get_logger(__name__)


def ach_count_invariant_enabled() -> bool:
    return env.flag(ACH_COUNT_INVARIANT_ENV, "0").strip() == "shadow"


def record_ach_count_shadow(
    *, situation_id: str, prior: PriorJudgmentView, inc: IncrementalAnalysis
) -> None:
    """旗が shadow のときだけ検査し、違反があればログに出す (出力不変・例外は握る)。"""
    if not ach_count_invariant_enabled():
        return
    try:
        a = inc.analysis
        violations = check_ach_counts(
            prior.hypotheses,
            [(h.hypothesis, h.consistent, h.inconsistent) for h in a.hypotheses],
            [e.polarity for e in a.evidence],
            a.leading_hypothesis,
        )
        for v in violations:
            _log.info(EVENT_NAME, situation_id=situation_id, kind=v.kind, count=v.count)
    except Exception as e:  # noqa: BLE001 — 影の記録で評価を止めない
        _log.warning("ach_count_invariant_shadow_failed", situation_id=situation_id, error=str(e))
