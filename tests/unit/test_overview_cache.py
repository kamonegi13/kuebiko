"""overview の SWR キャッシュ (即返す・裏の計算は 1 本・失敗時は前の結果・古さの上限)。"""

from __future__ import annotations

import threading
from typing import Any

from src.ui.services.overview_cache import OverviewCache


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _wait_idle() -> None:
    for t in threading.enumerate():
        if t.name.startswith("overview-refresh"):
            t.join(timeout=5)


def test_first_call_computes_then_serves_cached() -> None:
    calls: list[int] = []

    def build(w: int) -> dict[str, Any]:
        calls.append(w)
        return {"n": len(calls)}

    cache = OverviewCache(build, clock=_Clock())
    assert cache.get(7) == {"n": 1}
    assert cache.get(7) == {"n": 1}
    assert calls == [7]


def test_stale_returns_old_immediately_and_refreshes_once() -> None:
    clock = _Clock()
    gate = threading.Event()
    calls: list[int] = []

    def build(w: int) -> dict[str, Any]:
        calls.append(w)
        if len(calls) > 1:
            gate.wait(5)
        return {"n": len(calls)}

    cache = OverviewCache(build, clock=clock)
    cache.get(7)
    clock.now += 61
    assert cache.get(7) == {"n": 1}  # 即返す
    assert cache.get(7) == {"n": 1}  # 裏の計算中に重ねて起動しない
    gate.set()
    _wait_idle()
    assert len(calls) == 2
    assert cache.get(7) == {"n": 2}


def test_refresh_failure_keeps_previous_result() -> None:
    clock = _Clock()
    state = {"fail": False}

    def build(w: int) -> dict[str, Any]:
        if state["fail"]:
            raise RuntimeError("boom")
        return {"ok": True}

    cache = OverviewCache(build, clock=clock)
    cache.get(7)
    state["fail"] = True
    clock.now += 61
    assert cache.get(7) == {"ok": True}
    _wait_idle()
    assert cache.get(7) == {"ok": True}


def test_beyond_max_stale_computes_synchronously() -> None:
    clock = _Clock()
    calls: list[int] = []

    def build(w: int) -> dict[str, Any]:
        calls.append(w)
        return {"n": len(calls)}

    cache = OverviewCache(build, clock=clock)
    cache.get(7)
    clock.now += 601
    assert cache.get(7) == {"n": 2}


def test_warm_swallows_failure() -> None:
    def build(w: int) -> dict[str, Any]:
        raise RuntimeError("boom")

    OverviewCache(build).warm(7)
