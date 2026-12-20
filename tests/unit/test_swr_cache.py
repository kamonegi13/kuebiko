"""汎用 SwrCache / AsyncSwrCache の契約テスト。"""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from src.ui.services.swr_cache import AsyncSwrCache, SwrCache


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class TestSwrCache:
    def test_stale_returns_old_immediately_and_refreshes_once(self) -> None:
        clock = _Clock()
        cache: SwrCache[str, int] = SwrCache(
            name="test", fresh_seconds=60.0, clock=clock, bypass_in_pytest=False
        )
        gate = threading.Event()
        calls = 0

        def compute() -> int:
            nonlocal calls
            calls += 1
            if calls > 1:
                gate.wait(2.0)
            return calls

        assert cache.get_or_compute("k", compute) == 1
        assert cache.get_or_compute("k", compute) == 1
        assert calls == 1

        clock.now += 61.0
        assert cache.get_or_compute("k", compute) == 1  # 即返却
        assert cache.get_or_compute("k", compute) == 1  # 重複起動しない
        gate.set()
        for _ in range(100):
            if cache.get_or_compute("k", compute) == 2:
                break
            time.sleep(0.01)
        assert cache.get_or_compute("k", compute) == 2
        assert calls == 2

    def test_invalidate_prevents_stale_bg_writeback(self) -> None:
        clock = _Clock()
        cache: SwrCache[str, str] = SwrCache(
            name="test-gen", fresh_seconds=10.0, clock=clock, bypass_in_pytest=False
        )
        started = threading.Event()
        release = threading.Event()
        version = {"v": "v1"}

        def compute() -> str:
            if version["v"] == "bg":
                started.set()
                release.wait(2.0)
                return "stale-bg"
            return version["v"]

        assert cache.get_or_compute("k", compute) == "v1"
        clock.now += 11.0
        version["v"] = "bg"
        assert cache.get_or_compute("k", compute) == "v1"
        assert started.wait(2.0)

        # 裏更新の途中で invalidate → 新値 v2 を取得
        cache.invalidate()
        version["v"] = "v2"
        assert cache.get_or_compute("k", compute) == "v2"

        # 裏更新が完了しても世代不一致で書き戻されない
        release.set()
        time.sleep(0.05)
        assert cache.get_or_compute("k", compute) == "v2"

    def test_max_entries_evicts_oldest(self) -> None:
        clock = _Clock()
        cache: SwrCache[int, int] = SwrCache(
            name="test-evict",
            fresh_seconds=60.0,
            max_entries=2,
            clock=clock,
            bypass_in_pytest=False,
        )
        cache.get_or_compute(1, lambda: 10)
        clock.now += 1.0
        cache.get_or_compute(2, lambda: 20)
        clock.now += 1.0
        cache.get_or_compute(3, lambda: 30)
        assert 1 not in cache._entries
        assert set(cache._entries) == {2, 3}


class TestAsyncSwrCache:
    @pytest.mark.asyncio
    async def test_async_stale_returns_immediately_and_refreshes_once(self) -> None:
        clock = _Clock()
        cache: AsyncSwrCache[str, int] = AsyncSwrCache(
            name="test-async", fresh_seconds=60.0, clock=clock, bypass_in_pytest=False
        )
        gate = asyncio.Event()
        calls = 0

        async def compute() -> int:
            nonlocal calls
            calls += 1
            if calls > 1:
                await gate.wait()
            return calls

        assert await cache.get_or_compute("k", compute) == 1
        clock.now += 61.0
        assert await cache.get_or_compute("k", compute) == 1
        assert await cache.get_or_compute("k", compute) == 1
        gate.set()
        for _ in range(50):
            if await cache.get_or_compute("k", compute) == 2:
                break
            await asyncio.sleep(0.01)
        assert await cache.get_or_compute("k", compute) == 2
        assert calls == 2
