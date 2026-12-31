"""Ollama 過負荷時の自律縮退ガード (Phase 1-08)。

設計 SSoT: ``docs/design/north_star_master/02_detail_phase1_safety_and_core.md §2.5``。

- **発動閾値**:
  - 直近 15 分の Ollama P95 遅延 ``> 30,000ms``、または
  - ``hourly-collect`` 経過 ``> 20 分 (1,200 秒)``、または
  - 直近 10 呼出中の timeout ``>= 3 件``
- **復帰条件**:
  - 直近 15 分の Ollama P95 遅延 ``<= 15,000ms`` かつ timeout ``0 件`` が **2 周期連続**
- **縮退動作**:
  - バックログ (``body-translate-backlog``, ``pir-spotlight``, 非優先 ``eventnews``) をスキップ
  - 速報経路全体 (``triage``, ``triage_geo_rescue``, ``article_summary``,
    ``subject_harm_judge``, ``victim_record``) は保護
- **関門不能時の安全側フォールバック**:
  - ``#alert`` には送らず ``[未確認・縮退判定]`` を付して ``#japan_watch`` へ振り替え、
    ``overload_recheck_pending = 1`` を記録して復帰後に自動再判定する。
"""

from __future__ import annotations

from dataclasses import dataclass

TRIGGER_P95_MS = 30_000.0
TRIGGER_COLLECT_ELAPSED_SEC = 1_200.0
TRIGGER_RECENT_TIMEOUTS = 3

RECOVER_P95_MS = 15_000.0
RECOVER_CONSECUTIVE_CYCLES = 2

DEGRADED_GATE_PREFIX = "[未確認・縮退判定]"
DEGRADED_FALLBACK_CHANNEL = "japan_watch"

#: 過負荷時に自動スキップする非緊急バックログジョブ
SKIPPABLE_BACKLOG_JOBS: frozenset[str] = frozenset(
    {
        "body-translate-backlog",
        "pir-spotlight",
        "eventnews-stale-regen",
    }
)

#: 過負荷時も絶対にスキップしない速報中核ステップ
PROTECTED_URGENT_STEPS: frozenset[str] = frozenset(
    {
        "triage",
        "triage_geo_rescue",
        "article_summary",
        "subject_harm_judge",
        "victim_record",
    }
)


@dataclass(frozen=True)
class OverloadSnapshot:
    """直近窓の Ollama 負荷観測値。"""

    p95_ms_15m: float
    recent_timeouts_10: int
    hourly_collect_elapsed_sec: float = 0.0


@dataclass(frozen=True)
class OverloadState:
    """縮退状態マシンの不変スナップショット。"""

    active: bool = False
    healthy_streak: int = 0
    reason: str = ""


@dataclass(frozen=True)
class DegradedGateFallback:
    """関門判定不能時の安全側ルーティング結果。"""

    channel: str
    title_prefix: str
    overload_recheck_pending: bool
    reason: str


def evaluate_overload(prev: OverloadState, snap: OverloadSnapshot) -> OverloadState:
    """前回状態と最新観測から次の縮退状態を決定論で遷移させる。"""
    reasons: list[str] = []
    if snap.p95_ms_15m > TRIGGER_P95_MS:
        reasons.append(f"p95_ms={snap.p95_ms_15m:.0f}>{int(TRIGGER_P95_MS)}")
    if snap.hourly_collect_elapsed_sec > TRIGGER_COLLECT_ELAPSED_SEC:
        reasons.append(
            f"collect_elapsed={snap.hourly_collect_elapsed_sec:.0f}s>{int(TRIGGER_COLLECT_ELAPSED_SEC)}s"
        )
    if snap.recent_timeouts_10 >= TRIGGER_RECENT_TIMEOUTS:
        reasons.append(f"timeouts={snap.recent_timeouts_10}>={TRIGGER_RECENT_TIMEOUTS}")

    if reasons:
        return OverloadState(active=True, healthy_streak=0, reason="; ".join(reasons))

    if not prev.active:
        return OverloadState(active=False, healthy_streak=0, reason="")

    is_healthy = snap.p95_ms_15m <= RECOVER_P95_MS and snap.recent_timeouts_10 == 0
    if not is_healthy:
        return OverloadState(active=True, healthy_streak=0, reason=prev.reason or "recovering")

    next_streak = prev.healthy_streak + 1
    if next_streak >= RECOVER_CONSECUTIVE_CYCLES:
        return OverloadState(active=False, healthy_streak=0, reason="recovered")
    return OverloadState(
        active=True,
        healthy_streak=next_streak,
        reason=f"recovering ({next_streak}/{RECOVER_CONSECUTIVE_CYCLES})",
    )


def should_skip_job_on_overload(job_id: str, state: OverloadState) -> bool:
    """過負荷縮退中にスキップすべきバックログジョブなら True。"""
    return state.active and job_id in SKIPPABLE_BACKLOG_JOBS


def fallback_on_gate_unavailable(
    *,
    requested_channel: str,
    gate_name: str,
    error_reason: str,
) -> DegradedGateFallback:
    """関門判定がタイムアウト等で不能になった際の安全側フォールバックを返す。

    ``#alert`` への誤速報を防ぎ、必ず ``#japan_watch`` へ ``[未確認・縮退判定]`` 付きで
    振り替え、復帰後の自動再判定フラグ ``overload_recheck_pending=True`` を立てる。
    """
    target = DEGRADED_FALLBACK_CHANNEL if requested_channel == "alert" else requested_channel
    return DegradedGateFallback(
        channel=target,
        title_prefix=DEGRADED_GATE_PREFIX,
        overload_recheck_pending=True,
        reason=f"gate_unavailable:{gate_name}:{error_reason[:80]}",
    )


__all__ = [
    "DEGRADED_FALLBACK_CHANNEL",
    "DEGRADED_GATE_PREFIX",
    "PROTECTED_URGENT_STEPS",
    "RECOVER_CONSECUTIVE_CYCLES",
    "RECOVER_P95_MS",
    "SKIPPABLE_BACKLOG_JOBS",
    "TRIGGER_COLLECT_ELAPSED_SEC",
    "TRIGGER_P95_MS",
    "TRIGGER_RECENT_TIMEOUTS",
    "DegradedGateFallback",
    "OverloadSnapshot",
    "OverloadState",
    "evaluate_overload",
    "fallback_on_gate_unavailable",
    "should_skip_job_on_overload",
]
