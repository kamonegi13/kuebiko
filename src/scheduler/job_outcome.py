"""ジョブ結果の契約 (M2: JobOutcome)。

ジョブの記録を「例外が出なかった」ではなく「仕事がどうなったか」
(ok / empty / skipped / degraded / failed) として統一的に扱う。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

OutcomeStatus = Literal["ok", "empty", "skipped", "degraded", "failed"]

_ALL_STATUSES: tuple[OutcomeStatus, ...] = (
    "ok",
    "empty",
    "skipped",
    "degraded",
    "failed",
)


@dataclass(frozen=True)
class JobOutcome:
    """1 回のジョブまたはチェーン段の実行結果。"""

    status: OutcomeStatus
    counts: Mapping[str, int] = field(default_factory=dict)
    reason: str = ""  # 型名や固定の語。記事の本文・見出しは入れない


def outcome_from_result(result: object) -> JobOutcome:
    """移行中の受け皿: 既存の戻り値 (JobOutcome / None / dict) を JobOutcome に正規化する。"""
    if isinstance(result, JobOutcome):
        return result
    if result is None:
        return JobOutcome("ok", reason="untyped")
    if isinstance(result, Mapping):
        skipped = result.get("skipped")
        if isinstance(skipped, str) and skipped.strip():
            return JobOutcome("skipped", reason=skipped.strip()[:200])
        error = result.get("error")
        if error:
            return JobOutcome("failed", reason=str(error)[:200])
        if result.get("probe_broken"):
            return JobOutcome("failed", reason="probe_broken")
        counts = {
            str(k): v for k, v in result.items() if isinstance(v, int) and not isinstance(v, bool)
        }
        return JobOutcome("ok", counts=counts)
    return JobOutcome("ok", reason="untyped")


def aggregate(steps: Sequence[tuple[str, JobOutcome]]) -> JobOutcome:
    """チェーン各段の (step_id, JobOutcome) 列を 1 つの JobOutcome に集約する。"""
    counts: dict[str, int] = dict.fromkeys(_ALL_STATUSES, 0)
    buckets: dict[OutcomeStatus, list[str]] = {s: [] for s in _ALL_STATUSES}
    for step_id, outcome in steps:
        counts[outcome.status] += 1
        buckets[outcome.status].append(step_id)

    reason_parts: list[str] = []
    for key in ("failed", "degraded", "skipped"):
        if buckets[key]:
            reason_parts.append(f"{key}: {','.join(buckets[key])}")
    reason = "; ".join(reason_parts)[:200]

    total = len(steps)
    if total == 0:
        return JobOutcome("empty", counts=counts, reason=reason)
    if counts["failed"] == total:
        status: OutcomeStatus = "failed"
    elif counts["failed"] > 0 or counts["degraded"] > 0:
        status = "degraded"
    elif counts["skipped"] == total:
        status = "skipped"
    elif counts["empty"] == total - counts["skipped"]:
        status = "empty"
    else:
        status = "ok"
    return JobOutcome(status=status, counts=counts, reason=reason)


def legacy_status(outcome: JobOutcome) -> str:
    """既存の読み手 (job_last_run.status / job_run_log.status) 互換の文字列へ写像する。"""
    if outcome.status == "failed":
        return "failed"
    if outcome.status == "degraded":
        return "partial_failure"
    return "succeeded"
