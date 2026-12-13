"""KEV 入りを自分たちがいつ知ったか — 検知の遅れの測定 (純ロジック、P0)。

CISA の掲載日 (``dateAdded``) は日付だけなので、遅れは UTC の日単位で数える
(0 = 掲載と同じ日に検知)。検知の時刻 (``observed_at``) は表 ``kev_observations`` に残す。
従来の KEV 取り込みは 1 日 1 回 (TTL 24h) で、検知の時刻を残さず遅れを測れなかった。
前提と測定の線は docs/replay_prereg/vuln_notability_1213.md §8。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Final

#: 最終取得がこの時間より古ければ見張りが ⚠ (毎時のジョブが止まった目安)。
LAST_REFRESH_WARN_HOURS: Final = 6.0
#: ハートビートに出す遅れの集計の窓 (日)。
SUMMARY_WINDOW_DAYS: Final = 14


@dataclass(frozen=True)
class LagSummary:
    n: int
    p50: int | None
    p95: int | None
    max: int | None


def new_entries(
    prev: Mapping[str, date | None] | None, cur: Mapping[str, date | None]
) -> list[tuple[str, date | None]]:
    """前回のスナップショットに無かった CVE。前回が無い (初回・破損) と新規か分からないので空。"""
    if prev is None:
        return []
    return sorted(((c, d) for c, d in cur.items() if c not in prev), key=lambda e: e[0])


def lag_days(added: date | None, observed_at: datetime) -> int | None:
    """掲載日から検知までの日数 (UTC の日付の差)。掲載日が不明なら None。"""
    if added is None:
        return None
    at = observed_at if observed_at.tzinfo else observed_at.replace(tzinfo=UTC)
    return (at.astimezone(UTC).date() - added).days


def _nearest_rank(sorted_values: Sequence[int], q: float) -> int:
    rank = max(1, math.ceil(q * len(sorted_values)))
    return sorted_values[rank - 1]


def summarize(lags: Sequence[int]) -> LagSummary:
    if not lags:
        return LagSummary(0, None, None, None)
    ordered = sorted(lags)
    return LagSummary(
        n=len(ordered),
        p50=_nearest_rank(ordered, 0.5),
        p95=_nearest_rank(ordered, 0.95),
        max=ordered[-1],
    )


def format_line(summary: LagSummary, *, last_refresh_at: datetime | None, now: datetime) -> str:
    """日次ハートビートの 1 行。最終取得が古い (ジョブの停止) ときだけ ⚠。"""
    if last_refresh_at is None:
        return "⚠️KEV 検知: 最終取得が不明 (cache なし)"
    age_h = (now - last_refresh_at).total_seconds() / 3600
    stats = (
        f"{SUMMARY_WINDOW_DAYS} 日で {summary.n} 件・遅れ(日) p50 {summary.p50} / p95 {summary.p95}"
        if summary.n
        else f"{SUMMARY_WINDOW_DAYS} 日で 0 件"
    )
    mark = "⚠️" if age_h > LAST_REFRESH_WARN_HOURS else ""
    return f"{mark}KEV 検知: {stats}・最終取得 {age_h:.1f}h 前"
