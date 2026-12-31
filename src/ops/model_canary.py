"""P3-02: SFT 更新 (P3-A) / 非 SFT 切替 (P3-B) 共通 48–72h 対称 Canary 5 KPI 判定ロジック。

設計: docs/design/north_star_master/03_detail_phase2_3_4_models_and_convergence.md §2.3
- 1 項目でも赤信号 (``red``) なら即時ロールバック
  (``POST /api/v1/config-history/model_tiers/revert``)。
- 赤信号なしで黄信号 (``yellow``) が 1 項目以上なら観測窓を +48h 延長して原因調査。
- 全 5 項目が緑信号 (``green``) なら昇格確定。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

Verdict = Literal["green", "yellow", "red"]

#: 事前固定 5 KPI 閾値 (03_detail_phase2_3_4_models_and_convergence.md §2.3)
JSON_FAIL_GREEN_LT: Final[float] = 0.005  # < 0.5%
JSON_FAIL_RED_GE: Final[float] = 0.015  # >= 1.5%
JSON_CONSECUTIVE_RED_GE: Final[int] = 5

LATENCY_GREEN_LE: Final[float] = 0.10  # <= +10%
LATENCY_RED_GT: Final[float] = 0.25  # > +25%

DRIFT_GREEN_LE: Final[float] = 0.10  # <= 10pp
DRIFT_RED_GT: Final[float] = 0.15  # > 15pp


@dataclass(frozen=True)
class CanaryMetrics:
    """48–72h Canary 窓の実測 5 KPI 入力。"""

    #: JSON 構造化出力失敗率 (0.0..1.0)
    json_fail_rate: float
    #: 最大連続 JSON 構造化出力失敗件数
    json_max_consecutive_failures: int = 0
    #: 主要ステップ別の P50 遅延増減比 ((canary - baseline) / baseline, 例: +0.08 = +8%)
    step_p50_latency_deltas: Mapping[str, float] | None = None
    #: クラス分布ドリフトの絶対差最大値 (例: 0.06 = 6pp)
    class_drift_max_pp: float = 0.0
    #: #alert / #japan-watch 重大誤報件数 (委託先混入・創作)
    major_false_alerts: int = 0
    #: local: KB 漏れまたは未展開 {{}} 件数
    kb_or_template_leaks: int = 0


@dataclass(frozen=True)
class KpiCheck:
    """個別 KPI の判定結果。"""

    key: str
    verdict: Verdict
    value: Any
    detail: str


@dataclass(frozen=True)
class CanaryEvaluation:
    """5 KPI 総合判定結果。"""

    verdict: Verdict
    action: str
    checks: tuple[KpiCheck, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "action": self.action,
            "checks": [
                {"key": c.key, "verdict": c.verdict, "value": c.value, "detail": c.detail}
                for c in self.checks
            ],
        }


def _check_json_failure(rate: float, consecutive: int) -> KpiCheck:
    if rate >= JSON_FAIL_RED_GE or consecutive >= JSON_CONSECUTIVE_RED_GE:
        return KpiCheck(
            key="json_structured_failure",
            verdict="red",
            value={"rate": round(rate, 5), "max_consecutive": consecutive},
            detail=f"fail_rate={rate * 100:.2f}% / consecutive={consecutive} (red >=1.5% or >=5)",
        )
    if rate < JSON_FAIL_GREEN_LT:
        return KpiCheck(
            key="json_structured_failure",
            verdict="green",
            value={"rate": round(rate, 5), "max_consecutive": consecutive},
            detail=f"fail_rate={rate * 100:.2f}% (<0.5%)",
        )
    return KpiCheck(
        key="json_structured_failure",
        verdict="yellow",
        value={"rate": round(rate, 5), "max_consecutive": consecutive},
        detail=f"fail_rate={rate * 100:.2f}% (yellow 0.5-1.5%)",
    )


def _check_latency(deltas: Mapping[str, float] | None) -> KpiCheck:
    if not deltas:
        return KpiCheck(
            key="step_p50_latency",
            verdict="green",
            value={},
            detail="no step latency deltas exceeded threshold",
        )
    worst_step, worst_delta = max(deltas.items(), key=lambda kv: kv[1])
    rounded = {k: round(v, 4) for k, v in sorted(deltas.items())}
    if worst_delta > LATENCY_RED_GT:
        return KpiCheck(
            key="step_p50_latency",
            verdict="red",
            value=rounded,
            detail=f"{worst_step} +{worst_delta * 100:.1f}% (> +25% red)",
        )
    if worst_delta <= LATENCY_GREEN_LE:
        return KpiCheck(
            key="step_p50_latency",
            verdict="green",
            value=rounded,
            detail=f"max={worst_step} {worst_delta * 100:+.1f}% (<= +10%)",
        )
    return KpiCheck(
        key="step_p50_latency",
        verdict="yellow",
        value=rounded,
        detail=f"{worst_step} +{worst_delta * 100:.1f}% (yellow +10%..+25%)",
    )


def _check_drift(drift_pp: float) -> KpiCheck:
    abs_drift = abs(drift_pp)
    if abs_drift > DRIFT_RED_GT:
        return KpiCheck(
            key="class_distribution_drift",
            verdict="red",
            value=round(abs_drift, 4),
            detail=f"max_drift={abs_drift * 100:.1f}pp (> 15pp red)",
        )
    if abs_drift <= DRIFT_GREEN_LE:
        return KpiCheck(
            key="class_distribution_drift",
            verdict="green",
            value=round(abs_drift, 4),
            detail=f"max_drift={abs_drift * 100:.1f}pp (<= 10pp)",
        )
    return KpiCheck(
        key="class_distribution_drift",
        verdict="yellow",
        value=round(abs_drift, 4),
        detail=f"max_drift={abs_drift * 100:.1f}pp (yellow 10..15pp)",
    )


def _check_false_alerts(count: int) -> KpiCheck:
    if count >= 1:
        return KpiCheck(
            key="major_false_alerts",
            verdict="red",
            value=count,
            detail=f"{count} major false alerts (>= 1 red)",
        )
    return KpiCheck(
        key="major_false_alerts",
        verdict="green",
        value=0,
        detail="0 major false alerts",
    )


def _check_leaks(count: int) -> KpiCheck:
    if count >= 1:
        return KpiCheck(
            key="kb_or_template_leaks",
            verdict="red",
            value=count,
            detail=f"{count} local: KB or unrendered template leaks (>= 1 immediate stop)",
        )
    return KpiCheck(
        key="kb_or_template_leaks",
        verdict="green",
        value=0,
        detail="0 local: KB / unrendered template leaks",
    )


def evaluate_canary(metrics: CanaryMetrics) -> CanaryEvaluation:
    """5 KPI 契約に基づき green / yellow / red の対称 Canary 判定を返す。"""
    checks = (
        _check_json_failure(metrics.json_fail_rate, metrics.json_max_consecutive_failures),
        _check_latency(metrics.step_p50_latency_deltas),
        _check_drift(metrics.class_drift_max_pp),
        _check_false_alerts(metrics.major_false_alerts),
        _check_leaks(metrics.kb_or_template_leaks),
    )
    verdicts = {c.verdict for c in checks}
    if "red" in verdicts:
        return CanaryEvaluation(
            verdict="red",
            action="ROLLBACK_IMMEDIATELY: POST /api/v1/config-history/model_tiers/revert",
            checks=checks,
        )
    if "yellow" in verdicts:
        return CanaryEvaluation(
            verdict="yellow",
            action="EXTEND_48H: keep observation window open +48h and investigate yellow KPIs",
            checks=checks,
        )
    return CanaryEvaluation(
        verdict="green",
        action="PROMOTE: all 5 Canary KPIs passed",
        checks=checks,
    )


__all__ = [
    "DRIFT_GREEN_LE",
    "DRIFT_RED_GT",
    "JSON_CONSECUTIVE_RED_GE",
    "JSON_FAIL_GREEN_LT",
    "JSON_FAIL_RED_GE",
    "LATENCY_GREEN_LE",
    "LATENCY_RED_GT",
    "CanaryEvaluation",
    "CanaryMetrics",
    "KpiCheck",
    "Verdict",
    "evaluate_canary",
]
