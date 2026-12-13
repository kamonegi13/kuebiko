"""KEV 再導出 (shadow) の見張り (日次ハートビートの 1 行、P1)。情報の行で ⚠ は付けない。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.cti.kev_rederive import summarize
from src.cti.kev_rederive_store import fetch_recent
from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

WINDOW_DAYS = 7


def build_kev_rederive_line(
    repo: RunHistoryRepository, *, now: datetime | None = None
) -> str | None:
    try:
        at = now or datetime.now(UTC)
        s = summarize(fetch_recent(repo, since=at - timedelta(days=WINDOW_DAYS)))
        if s.n == 0:
            return None
        return (
            f"KEV 再導出 (shadow): {WINDOW_DAYS} 日で {s.n} 件・S3 に上がる {s.up} 件"
            f" (関連あり・未 alert/vuln {s.up_unalerted_relevant} 件)"
        )
    except Exception as e:  # noqa: BLE001
        _log.warning("kev_rederive_line_failed", error=f"{type(e).__name__}: {e}")
        return None
