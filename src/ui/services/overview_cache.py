"""overview の stale-while-revalidate キャッシュ (窓ごとに single-flight)。

前回の結果があれば即返し、TTL を過ぎていれば裏で 1 本だけ計算し直して差し替える。
結果が無い・古さの上限を超えたときだけ同期で計算する。裏の失敗はログに出して前の結果を返し続ける。
計算時刻は結果の ``as_of`` に入っている。
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from src.logging_config import get_logger

_log = get_logger(__name__)

#: この秒数を過ぎたら裏で計算し直す。
FRESH_SECONDS = 60.0
#: この秒数を超えた結果は返さず同期で計算する。
MAX_STALE_SECONDS = 600.0

Builder = Callable[[int], dict[str, Any]]


class OverviewCache:
    def __init__(
        self,
        builder: Builder,
        *,
        fresh_seconds: float = FRESH_SECONDS,
        max_stale_seconds: float = MAX_STALE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._builder = builder
        self._fresh = fresh_seconds
        self._max_stale = max_stale_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[int, tuple[float, dict[str, Any]]] = {}
        self._refreshing: set[int] = set()
        self._sync_locks: dict[int, threading.Lock] = {}

    def get(self, window: int) -> dict[str, Any]:
        with self._lock:
            entry = self._entries.get(window)
        if entry is None:
            return self._compute_sync(window)
        age = self._clock() - entry[0]
        if age >= self._max_stale:
            return self._compute_sync(window)
        if age >= self._fresh:
            self._start_refresh(window)
        return entry[1]

    def warm(self, window: int) -> None:
        """起動時の温め。失敗はログに出し、呼び出し側は起動を続ける。"""
        try:
            self._compute_sync(window)
        except Exception as e:  # noqa: BLE001
            _log.warning("overview_warm_failed", window=window, error=str(e))

    def _compute_sync(self, window: int) -> dict[str, Any]:
        with self._lock:
            gate = self._sync_locks.setdefault(window, threading.Lock())
        with gate:  # 同じ窓の同期計算は 1 本。待った側は直前の結果を使う
            with self._lock:
                entry = self._entries.get(window)
            if entry is not None and self._clock() - entry[0] < self._fresh:
                return entry[1]
            return self._compute(window)

    def _compute(self, window: int) -> dict[str, Any]:
        data = self._builder(window)
        with self._lock:
            self._entries[window] = (self._clock(), data)
        return data

    def _start_refresh(self, window: int) -> None:
        with self._lock:
            if window in self._refreshing:
                return
            self._refreshing.add(window)
        threading.Thread(
            target=self._refresh, args=(window,), name=f"overview-refresh-{window}", daemon=True
        ).start()

    def _refresh(self, window: int) -> None:
        try:
            self._compute(window)
        except Exception as e:  # noqa: BLE001
            _log.warning("overview_refresh_failed", window=window, error=str(e))
        finally:
            with self._lock:
                self._refreshing.discard(window)


def _build(window: int) -> dict[str, Any]:
    from src.ui.services.overview import build_overview

    return build_overview(window_days=window)


# 本番の singleton は 5 分で裏更新し、24 時間以内は同期ブロックせず即返却 (SWR) する。
# (クラス既定の FRESH_SECONDS / MAX_STALE_SECONDS は既存契約テスト互換のため維持)
overview_cache = OverviewCache(
    _build,
    fresh_seconds=300.0,
    max_stale_seconds=86400.0,
)
