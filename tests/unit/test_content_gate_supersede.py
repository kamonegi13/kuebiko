"""CT-03 事象ニュースの古い人数・日付なし但し書き検査器のテスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.content_gates.event_supersede import (
    DatedText,
    apply_caveat_asof,
    casualty_counts,
    caveat_asof_hits,
    count_supersede_hits,
)
from src.eventnews.models import EventNewsDraft, FactItem

T0 = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)


def _draft(
    *,
    headline: str = "事件の続報",
    bluf: str = "状況が推移している。",
    key_points: list[str] | None = None,
    caveats: list[FactItem] | None = None,
) -> EventNewsDraft:
    return EventNewsDraft(
        headline=headline,
        bluf=bluf,
        key_points=key_points or [],
        facts=[FactItem(text="事実", source_index=1)],
        caveats=caveats or [],
    )


def test_older_death_toll_hits_when_newer_source_has_more() -> None:
    """12 時間以上後の出典で死者数が増えているのに古い数を書いていれば当たり。"""
    sources = [
        DatedText(1, T0, "この攻撃で3人が死亡した。"),
        DatedText(2, T0 + timedelta(hours=18), "当局は死者12人と発表した。"),
    ]
    draft = _draft(headline="攻撃で3人が死亡", bluf="3人が死亡した。")
    hits = count_supersede_hits(draft, sources)
    assert [h.field_name for h in hits] == ["headline", "bluf"]
    assert all(h.rule == "count_superseded:dead" for h in hits)


def test_newer_source_within_12h_does_not_hit() -> None:
    """12 時間未満の差は当たりにしない。"""
    sources = [
        DatedText(1, T0, "3人が死亡した。"),
        DatedText(2, T0 + timedelta(hours=11), "死者12人となった。"),
    ]
    draft = _draft(headline="3人が死亡")
    assert count_supersede_hits(draft, sources) == []


def test_lower_newer_count_does_not_hit() -> None:
    """新しい出典の数が少ない場合は訂正と数え方の違いを区別できないため当たりにしない。"""
    sources = [
        DatedText(1, T0, "死者10人と報じられた。"),
        DatedText(2, T0 + timedelta(hours=24), "死者4人と訂正された。"),
    ]
    draft = _draft(headline="死者10人")
    assert count_supersede_hits(draft, sources) == []


def test_injured_count_not_read_as_deaths() -> None:
    """「3 人が死亡し、40 人が負傷」で dead は 3 だけ、injured は 40 だけ。"""
    counts = casualty_counts("3 人が死亡し、40 人が負傷した。")
    assert counts["dead"] == frozenset({3})
    assert counts["injured"] == frozenset({40})


def test_english_number_words_are_counted() -> None:
    """英語の数詞 two〜twenty を数字へ直して数える。"""
    counts = casualty_counts("At least five people were killed and twelve injured.")
    assert counts["dead"] == frozenset({5})
    assert counts["injured"] == frozenset({12})


def test_old_unsettled_caveat_gets_date_prefix() -> None:
    """最新記事より 24 時間以上古い出典の未確定但し書きに日本時間の日時前置きを付ける。"""
    sources = [
        DatedText(1, datetime(2026, 12, 20, 16, 0, tzinfo=UTC), "侵入経路は未確認"),
        DatedText(2, datetime(2026, 12, 22, 10, 0, tzinfo=UTC), "最新報告"),
    ]
    # 2026-12-20 16:00 UTC = 2026-12-21 01:00 JST
    draft = _draft(caveats=[FactItem(text="侵入経路は未確認である。", source_index=1)])
    hits = caveat_asof_hits(draft, sources)
    assert len(hits) == 1
    assert hits[0].after == "12月21日の記事の時点では、侵入経路は未確認である。"
    updated = apply_caveat_asof(draft, hits)
    assert updated.caveats[0].text == "12月21日の記事の時点では、侵入経路は未確認である。"


def test_caveat_with_date_is_left() -> None:
    """既に日付や「時点」が書かれている但し書きには前置きを付けない。"""
    sources = [
        DatedText(1, T0, "調査中"),
        DatedText(2, T0 + timedelta(hours=48), "最新"),
    ]
    draft = _draft(
        caveats=[
            FactItem(text="12月20日時点では調査中である。", source_index=1),
            FactItem(text="当初時点では詳細不明だった。", source_index=1),
        ]
    )
    assert caveat_asof_hits(draft, sources) == []
