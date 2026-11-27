"""RSS ループの並び (エイジング) と救済の後段化の shadow (2026-11-28、D4 O2・エイジング)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import src.pipeline.loop_priority as lp
from src.pipeline.loop_priority import (
    AGED_CARRIED_RUNS,
    Candidate,
    CarryoverStore,
    compare_orders,
    defer_mode,
    priority_mode,
)
from src.storage.run_history import RunHistoryRepository

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def _c(i: str, rank: int = 1, rescued: bool = False, carried: int = 0, age_h: int = 1) -> Candidate:
    return Candidate(
        article_id=i,
        importance_rank=rank,
        is_analysis_only=rescued,
        carried=carried,
        published=NOW - timedelta(hours=age_h),
    )


def test_aged_article_comes_first_within_same_importance_and_delivery() -> None:
    result = compare_orders([_c("new", age_h=1), _c("old", carried=AGED_CARRIED_RUNS, age_h=5)], 1)

    assert result.new_selected == ("old",)
    assert result.old_selected == ("new",)


def test_importance_and_delivery_still_dominate_aging() -> None:
    cands = [_c("hi", rank=0), _c("aged_rescued", rescued=True, carried=5), _c("aged", carried=5)]

    assert compare_orders(cands, 3).new_selected == ("hi", "aged", "aged_rescued")


def test_overlap_and_diff_counts() -> None:
    cands = [_c("a", age_h=1), _c("b", age_h=2), _c("c", carried=3, age_h=9)]

    r = compare_orders(cands, 2)

    assert set(r.old_selected) == {"a", "b"} or r.old_selected[0] == "a"
    assert r.only_new == ("c",) and len(r.only_old) == 1


def test_carryover_counts_runs_and_expires(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "t.db")
    store = CarryoverStore(repo, now=NOW)
    assert store.bump(["u1"]) == {lp.url_key("u1"): 0}
    assert CarryoverStore(repo, now=NOW + timedelta(hours=1)).bump(["u1"]) == {lp.url_key("u1"): 1}
    assert CarryoverStore(repo, now=NOW + timedelta(hours=2)).bump(["u1"]) == {lp.url_key("u1"): 2}
    CarryoverStore(repo, now=NOW + timedelta(days=15)).purge()
    assert CarryoverStore(repo, now=NOW + timedelta(days=15)).bump(["u1"]) == {lp.url_key("u1"): 0}


def test_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (lp.PRIORITY_FLAG, lp.DEFER_FLAG):
        monkeypatch.delenv(name, raising=False)
    assert priority_mode() == "off" and defer_mode() == "off"
    monkeypatch.setenv(lp.PRIORITY_FLAG, "shadow")
    monkeypatch.setenv(lp.DEFER_FLAG, "shadow")
    assert priority_mode() == "shadow" and defer_mode() == "shadow"
    # 適用 (=1) は未実装: shadow 扱いに倒す (配信の順を変えない)
    monkeypatch.setenv(lp.PRIORITY_FLAG, "1")
    assert priority_mode() == "shadow"
