"""汎用 Stale-While-Revalidate (SWR) キャッシュ。

重い集計・外部疎通エンドポイントを共通の仕組みで数 ms 化する。
- 初回 (cold) または ``invalidate()`` 直後は per-key lock で 1 本だけ同期計算 (stampede 防止)
- TTL 経過後のリクエストは直前の結果を即返却しつつ、裏で 1 本だけ再計算して差し替える
- ``invalidate()`` は世代カウンタを進め、進行中の裏更新による古い値の書き戻しを防ぐ
- ``bypass_in_pytest=True`` (既定) により、既存エンドポイントテスト間のキャッシュ汚染を防ぐ
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable

from src.logging_config import get_logger
from src.tools import env

_log = get_logger(__name__)


def _in_pytest() -> bool:
    return bool(env.flag("PYTEST_CURRENT_TEST"))


class SwrCache[K, V]:
    """同期エンドポイント (threadpool 実行) 向けのスレッドセーフ SWR キャッシュ。"""

    def __init__(
        self,
        *,
        name: str,
        fresh_seconds: float = 300.0,
        max_entries: int = 64,
        clock: Callable[[], float] = time.monotonic,
        bypass_in_pytest: bool = True,
    ) -> None:
        self._name = name
        self._fresh = fresh_seconds
        self._max_entries = max(1, max_entries)
        self._clock = clock
        self._bypass_in_pytest = bypass_in_pytest
        self._lock = threading.Lock()
        self._entries: dict[K, tuple[float, V]] = {}
        self._refreshing: set[K] = set()
        self._sync_locks: dict[K, threading.Lock] = {}
        self._gen = 0

    def get_or_compute(self, key: K, compute: Callable[[], V]) -> V:
        if self._bypass_in_pytest and _in_pytest():
            return compute()
        with self._lock:
            entry = self._entries.get(key)
        if entry is not None:
            if (self._clock() - entry[0]) >= self._fresh:
                self._start_refresh(key, compute)
            return entry[1]

        with self._lock:
            gate = self._sync_locks.setdefault(key, threading.Lock())
        with gate:
            with self._lock:
                entry = self._entries.get(key)
                if entry is not None:
                    return entry[1]
                gen = self._gen
            value = compute()
            self._store(key, value, gen)
            return value

    def warm(self, key: K, compute: Callable[[], V]) -> None:
        """起動時ウォームアップ。失敗はログに出して起動を止めない。"""
        try:
            self.get_or_compute(key, compute)
        except Exception as e:  # noqa: BLE001
            _log.warning("swr_warm_failed", cache=self._name, key=str(key), error=str(e))

    def invalidate(self) -> None:
        with self._lock:
            self._gen += 1
            self._entries.clear()

    def invalidate_key(self, key: K) -> None:
        with self._lock:
            self._gen += 1
            self._entries.pop(key, None)

    def _store(self, key: K, value: V, gen: int) -> None:
        with self._lock:
            if gen != self._gen:
                return
            self._entries[key] = (self._clock(), value)
            if len(self._entries) > self._max_entries:
                oldest_key = min(self._entries, key=lambda k: self._entries[k][0])
                self._entries.pop(oldest_key, None)

    def _start_refresh(self, key: K, compute: Callable[[], V]) -> None:
        with self._lock:
            if key in self._refreshing:
                return
            self._refreshing.add(key)
            gen = self._gen

        def _run() -> None:
            try:
                value = compute()
                self._store(key, value, gen)
            except Exception as e:  # noqa: BLE001 — 裏更新失敗時は前回の値を維持
                _log.warning("swr_bg_refresh_failed", cache=self._name, key=str(key), error=str(e))
            finally:
                with self._lock:
                    self._refreshing.discard(key)

        threading.Thread(target=_run, name=f"swr-{self._name}", daemon=True).start()


class AsyncSwrCache[K, V]:
    """async def エンドポイント (外部疎通等) 向けの SWR キャッシュ。"""

    def __init__(
        self,
        *,
        name: str,
        fresh_seconds: float = 120.0,
        max_entries: int = 32,
        clock: Callable[[], float] = time.monotonic,
        bypass_in_pytest: bool = True,
    ) -> None:
        self._name = name
        self._fresh = fresh_seconds
        self._max_entries = max(1, max_entries)
        self._clock = clock
        self._bypass_in_pytest = bypass_in_pytest
        self._entries: dict[K, tuple[float, V]] = {}
        self._refreshing: set[K] = set()
        self._bg_tasks: set[asyncio.Task[None]] = set()
        self._sync_locks: dict[K, asyncio.Lock] = {}
        self._gen = 0

    async def get_or_compute(self, key: K, compute: Callable[[], Awaitable[V]]) -> V:
        if self._bypass_in_pytest and _in_pytest():
            return await compute()
        entry = self._entries.get(key)
        if entry is not None:
            if (self._clock() - entry[0]) >= self._fresh:
                self._start_refresh(key, compute)
            return entry[1]

        gate = self._sync_locks.setdefault(key, asyncio.Lock())
        async with gate:
            entry = self._entries.get(key)
            if entry is not None:
                return entry[1]
            gen = self._gen
            value = await compute()
            self._store(key, value, gen)
            return value

    def invalidate(self) -> None:
        self._gen += 1
        self._entries.clear()

    def invalidate_key(self, key: K) -> None:
        self._gen += 1
        self._entries.pop(key, None)

    def _store(self, key: K, value: V, gen: int) -> None:
        if gen != self._gen:
            return
        self._entries[key] = (self._clock(), value)
        if len(self._entries) > self._max_entries:
            oldest_key = min(self._entries, key=lambda k: self._entries[k][0])
            self._entries.pop(oldest_key, None)

    def _start_refresh(self, key: K, compute: Callable[[], Awaitable[V]]) -> None:
        if key in self._refreshing:
            return
        self._refreshing.add(key)
        gen = self._gen

        async def _run() -> None:
            try:
                value = await compute()
                self._store(key, value, gen)
            except Exception as e:  # noqa: BLE001
                _log.warning("swr_bg_refresh_failed", cache=self._name, key=str(key), error=str(e))
            finally:
                self._refreshing.discard(key)

        task = asyncio.create_task(_run(), name=f"swr-{self._name}")
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
