"""P1-16: event_news 5 条件差分更新トリガと単独非レーン記事スキップの単体テスト。"""

from __future__ import annotations

from src.eventnews.stale_regen import (
    StaleRow,
    rank_stale,
    should_skip_solo_non_lane_prose,
    stale_reasons,
)


def _row(**kw: object) -> StaleRow:
    base: dict[str, object] = {
        "item_id": "ev-1",
        "version_generated_at": "2026-12-30T00:00:00+00:00",
        "n_members": 2,
        "n_after": 0,
        "alert_after": False,
        "alert_before": False,
        "last_reported_at": "2026-12-30T01:00:00+00:00",
    }
    base.update(kw)
    return StaleRow(**base)  # type: ignore[arg-type]


def test_five_condition_differential_reasons_and_ranking() -> None:
    assert stale_reasons(_row()) == ()
    assert stale_reasons(_row(n_after=3)) == ("new_members",)
    assert stale_reasons(_row(has_retraction=True)) == ("retraction",)
    assert stale_reasons(_row(has_correction=True)) == ("correction",)
    assert stale_reasons(_row(confidence_dropped=True)) == ("confidence_drop",)
    assert stale_reasons(_row(was_split=True)) == ("event_split",)

    # 訂正・撤回・分割は通常の new_members より優先される
    r_new = _row(item_id="ev-new", n_after=5)
    r_cor = _row(item_id="ev-cor", has_correction=True)
    ranked = rank_stale([r_new, r_cor], min_new=3)
    assert [r.item_id for r, _ in ranked] == ["ev-cor", "ev-new"]


def test_should_skip_solo_non_lane_prose() -> None:
    assert should_skip_solo_non_lane_prose(n_members=1, lanes=()) is True
    assert should_skip_solo_non_lane_prose(n_members=1, lanes=("A1",)) is False
    assert should_skip_solo_non_lane_prose(n_members=1, lanes=("B",)) is False
    assert should_skip_solo_non_lane_prose(n_members=2, lanes=()) is False
