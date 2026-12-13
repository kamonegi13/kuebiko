"""KEV 検知の見張り (日次ハートビートの 1 行、P0、2026-12-13)。

毎時の更新が止まっていないか (最終取得が 6h 超で ⚠) と、直近 14 日の検知の遅れ (日) を出す。
失敗しても行が出ないだけでハートビート本体は止めない。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.cti.kev_observation import SUMMARY_WINDOW_DAYS, format_line, summarize
from src.cti.kev_observation_store import fetch_lags
from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository
from src.tools.kev_client import last_refresh_at

_log = get_logger(__name__)


def build_kev_detection_line(
    repo: RunHistoryRepository, *, now: datetime | None = None
) -> str | None:
    try:
        at = now or datetime.now(UTC)
        lags = fetch_lags(repo, since=at - timedelta(days=SUMMARY_WINDOW_DAYS))
        return format_line(summarize(lags), last_refresh_at=last_refresh_at(), now=at)
    except Exception as e:  # noqa: BLE001
        _log.warning("kev_detection_line_failed", error=f"{type(e).__name__}: {e}")
        return None
