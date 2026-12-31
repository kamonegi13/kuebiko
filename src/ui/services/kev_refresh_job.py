"""KEV catalog の毎時更新と検知時刻の記録 (P0、2026-12-13)。

従来の更新は app 起動時と pipeline 開始時の TTL ゲート (24h) だけで、KEV 入りの検知が最大 1 日遅れ、
検知の時刻も残らず遅れを測れなかった。毎時保守チェーンの先頭で更新し (後続の段が新しい状態を見る)、
前回との差で新しく KEV に入った CVE を ``kev_observations`` に記録する。LLM なし。

CISA の公開カタログを取得するだけで、こちらの情報は何も送らない (CLAUDE.md §9 適合)。
失敗は握って既存 cache のまま続ける (``refresh_kev_catalog`` が degrade する)。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from src.cti.kev_observation import lag_days, new_entries
from src.cti.kev_observation_store import record_observations
from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository
from src.tools.kev_client import get_kev_added_dates, read_kev_snapshot, refresh_kev_catalog

_log = get_logger(__name__)

#: 毎時の呼び出しで「新しい」とみなす cache の年齢。毎時 1 回は必ず取りに行く値 (50 分)。
HOURLY_MAX_AGE_SECONDS = 50 * 60


def refresh_and_record(repo: Any, *, now: datetime | None = None) -> dict[str, int]:
    """KEV を更新し、新しく入った CVE を記録する。要約 (件数だけ) を返す。"""
    at = now or datetime.now(UTC)
    previous = read_kev_snapshot()
    total = refresh_kev_catalog(max_age_seconds=HOURLY_MAX_AGE_SECONDS)
    fresh = new_entries(previous, get_kev_added_dates())
    written = record_observations(repo, fresh, observed_at=at) if fresh else 0
    if fresh:
        from src.cti.kev_standalone import create_standalone_kev_events

        create_standalone_kev_events(repo, fresh, now=at)
    for cve, added in fresh:
        _log.info("kev_observed", cve=cve, lag_days=lag_days(added, at))
    return {"total": total, "new": len(fresh), "recorded": written}


async def run_kev_refresh_hourly() -> dict[str, Any]:
    """毎時ジョブの入口。ネットワークと DB は別スレッドで (イベントループを塞がない)。"""
    try:
        return await asyncio.to_thread(refresh_and_record, RunHistoryRepository())
    except Exception as e:  # noqa: BLE001 — 取得・記録の失敗でチェーンを止めない
        err = f"{type(e).__name__}: {e}"
        _log.warning("kev_refresh_hourly_failed", error=err)
        return {"total": 0, "new": 0, "recorded": 0, "error": err[:200]}


__all__ = ["HOURLY_MAX_AGE_SECONDS", "refresh_and_record", "run_kev_refresh_hourly"]
