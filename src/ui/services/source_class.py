"""成果ゼロの情報源を原因別に 9 分類する (JB-08)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from src.storage.records import SourceFetchHealth

SourceHealthClass = Literal[
    "ok",
    "blocked",
    "fetch_error",
    "parser",
    "url_collapse",
    "dead",
    "quiet",
    "filtered",
    "no_yield",
]

_BLOCKED_HTTP_STATUSES: frozenset[int] = frozenset({401, 403, 429})
_FAILURE_THRESHOLD = 3
_OK_DAYS = 30
_QUIET_DAYS = 30
_DEAD_DAYS = 90


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def classify_source(
    h: SourceFetchHealth | None,
    last_article_at: datetime | None,
    rejections_30d: int,
    *,
    now: datetime,
) -> SourceHealthClass:
    """1 ソースの直近 30 日の状態を 9 種のいずれかに分類する (上から優先)。

    1. 直近 30 日に保存あり → ``ok``
    2. HTTP 401/403/429 かつ連続失敗 3 以上 → ``blocked``
    3. 連続失敗 3 以上 → ``fetch_error``
    4. 取得成功だが offered=0 → ``parser``
    5. offered > distinct → ``url_collapse``
    6. newest_item_at が 90 日超 → ``dead``
    7. newest_item_at が 30 日超 → ``quiet``
    8. 30 日の落選が 1 件以上 → ``filtered``
    9. その他 → ``no_yield``
    """
    now_utc = _aware(now)
    if last_article_at is not None and (now_utc - _aware(last_article_at)) <= timedelta(
        days=_OK_DAYS
    ):
        return "ok"
    if h is not None and h.consecutive_failures >= _FAILURE_THRESHOLD:
        if h.last_http_status in _BLOCKED_HTTP_STATUSES:
            return "blocked"
        return "fetch_error"
    if h is not None and h.last_ok_at is not None and h.items_offered == 0:
        return "parser"
    if h is not None and h.items_offered > h.items_distinct:
        return "url_collapse"
    if h is not None and h.newest_item_at is not None:
        age = now_utc - _aware(h.newest_item_at)
        if age > timedelta(days=_DEAD_DAYS):
            return "dead"
        if age > timedelta(days=_QUIET_DAYS):
            return "quiet"
    if rejections_30d >= 1:
        return "filtered"
    return "no_yield"
