"""状況総括の総括の入力 (決定論): 増減の最小件数・比較できる前期間・新規と再出現・常設の問い。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from src.synthesis.grounded.overall_inputs import (
    SMALL_SAMPLE_CASES,
    StandingMove,
    WindowSnapshot,
    build_overall_inputs,
    classify,
    comparable_previous,
    entity_changes,
    overall_confidence,
    snapshot,
    standing_moves,
)
from src.synthesis.grounded.patterns import build_patterns
from tests.unit.synthesis_pattern_fixtures import BREACH, EXPLOIT, JP, attrs, j

DAY0 = datetime(2026, 11, 26, 15, 0, tzinfo=UTC)


def _snap(
    start: datetime,
    *,
    hours: float = 19.5,
    total: int = 4,
    keys: tuple[tuple[str, int], ...] = (),
    entities: frozenset[str] = frozenset(),
    known_country: int | None = None,
) -> WindowSnapshot:
    return WindowSnapshot(
        period_start=start,
        period_end=start + timedelta(hours=hours),
        total=total,
        s3=0,
        japan=0,
        key_counts=keys,
        entities=entities,
        known_country=total if known_country is None else known_country,
    )


# --- classify ---------------------------------------------------------------


def test_small_difference_is_not_a_trend() -> None:
    d = classify("総数", 4, 3)
    assert not d.is_trend
    assert d.direction == "flat"
    assert d.word == "差は小さい"


def test_small_base_is_not_a_trend_even_from_zero() -> None:
    assert not classify("総数", 2, 0).is_trend  # 大きい方が 3 件未満


def test_from_zero_to_three_is_increase() -> None:
    d = classify("総数", 3, 0)
    assert d.is_trend and d.direction == "up" and d.word == "増加"


def test_ratio_below_threshold_is_not_a_trend() -> None:
    assert not classify("総数", 12, 10).is_trend  # 差 2・比 1.2


def test_decrease_with_ratio() -> None:
    d = classify("総数", 3, 8)
    assert d.is_trend and d.word == "減少"


def test_equal_counts_say_same() -> None:
    assert classify("総数", 5, 5).word == "同数"


def test_no_previous_is_not_compared() -> None:
    d = classify("総数", 9, None)
    assert not d.is_trend and d.word == "比べない"


# --- comparable_previous ----------------------------------------------------


def test_no_history_is_not_comparable() -> None:
    prev, note = comparable_previous(_snap(DAY0), (), "daily")
    assert prev is None and "記録が無い" in note


def test_gap_day_is_not_comparable() -> None:
    cur = _snap(DAY0)
    prev, note = comparable_previous(cur, (_snap(DAY0 - timedelta(days=2)),), "daily")
    assert prev is None and "直前の期間" in note


def test_morning_partial_day_is_not_compared_with_full_day() -> None:
    cur = _snap(DAY0, hours=6.5)
    prev, note = comparable_previous(cur, (_snap(DAY0 - timedelta(days=1), hours=19.5),), "daily")
    assert prev is None
    assert "集計の長さが違う" in note and "6 時間" in note


def test_same_length_previous_day_is_comparable() -> None:
    cur = _snap(DAY0)
    prev, _ = comparable_previous(cur, (_snap(DAY0 - timedelta(days=1)),), "daily")
    assert prev is not None


def test_two_short_partial_days_are_not_comparable() -> None:
    cur = _snap(DAY0, hours=10.7)
    prev, note = comparable_previous(cur, (_snap(DAY0 - timedelta(days=1), hours=7.2),), "daily")
    assert prev is None
    assert "集計が短い" in note


# --- snapshot / entities ----------------------------------------------------


def test_snapshot_counts_cases_by_region_and_kind() -> None:
    js = (j("a", "アルファで漏えい。"), j("b", "ベータで漏えい。"), j("c", "ガンマ悪用。"))
    at = {
        "a": attrs(countries=JP, kinds=BREACH, s3=True),
        "b": attrs(countries=JP, kinds=BREACH, links=frozenset({"actor:Fox Kitten"})),
        "c": attrs(countries=frozenset({"US"}), kinds=EXPLOIT, techniques=frozenset({"T1190"})),
    }
    s = snapshot(js, at, period_start=DAY0, period_end=DAY0 + timedelta(days=1))
    assert s.total == 3 and s.s3 == 1 and s.japan == 2
    assert s.count("日本の侵害・情報漏えい") == 2
    assert s.count("海外の脆弱性の悪用・攻撃活動") == 1
    assert "technique:T1190" in s.entities


def test_entity_changes_new_returning_and_continuing() -> None:
    js = (j("a", "アルファで漏えい。"), j("b", "ベータで漏えい。"))
    at = {
        "a": attrs(links=frozenset({"actor:Fox Kitten", "actor:Volt Typhoon"})),
        "b": attrs(links=frozenset({"malware_family:LockBit"})),
    }
    plan = build_patterns(js, at)
    history = (
        _snap(DAY0, entities=frozenset({"actor:Volt Typhoon"})),
        _snap(DAY0 - timedelta(days=1), entities=frozenset({"malware_family:LockBit"})),
    )
    got = {e.label: e.status for e in entity_changes(plan, history, {})}
    assert got == {"Fox Kitten": "new", "LockBit": "returning"}


def test_entity_changes_without_history_are_empty() -> None:
    plan = build_patterns((j("a", "アルファ。"),), {"a": attrs(links=frozenset({"actor:X1"}))})
    assert entity_changes(plan, (), {}) == ()


def test_entity_changes_deduplicates_case_insensitively_and_prefers_capitalized() -> None:
    js = (j("a", "アルファで漏えい。"), j("b", "ベータで漏えい。"))
    at = {
        "a": attrs(links=frozenset({"actor:bravox", "malware_family:BravoX"})),
        "b": attrs(links=frozenset({"actor:delta", "actor:echo"})),
    }
    plan = build_patterns(js, at)
    history = (
        _snap(DAY0, entities=frozenset({"malware_family:DELTA"})),
        _snap(DAY0 - timedelta(days=1), entities=frozenset({"actor:Echo"})),
    )
    got = [(e.label, e.status) for e in entity_changes(plan, history, {})]
    assert got == [("BravoX", "new"), ("echo", "returning")]


def test_entity_changes_checks_prior_claim_text_for_unlinked_names() -> None:
    js = (j("a", "NemesIIS と WISP の観測。"),)
    at = {
        "a": attrs(
            links=frozenset(
                {"malware_family:NemesIIS", "malware_family:WISP", "malware_family:EchoFox"}
            )
        )
    }
    plan = build_patterns(js, at)
    history = (
        WindowSnapshot(
            DAY0,
            DAY0 + timedelta(days=1),
            1,
            1,
            0,
            claim_text="CVE-2026-142748 (NemesIIS) の悪用が継続。",
        ),
        WindowSnapshot(
            DAY0 - timedelta(days=1),
            DAY0,
            1,
            0,
            0,
            claim_text="EchoFox の活動を確認。",
        ),
    )
    got = [(e.label, e.status) for e in entity_changes(plan, history, {})]
    assert got == [("EchoFox", "returning"), ("WISP", "new")]


# --- standing ---------------------------------------------------------------


def _card(
    revs: list[dict[str, Any]], question: str = "日本の組織への攻撃は悪化しているか"
) -> dict[str, Any]:
    return {"assessed": True, "question": question, "trajectory": revs}


def _rev(rev: int, at: datetime, delta: str, head: str, conf: str = "moderate") -> dict[str, Any]:
    return {
        "rev": rev,
        "at": at.isoformat(),
        "delta_type": delta,
        "claim_head": head,
        "confidence": conf,
        "reason": "新しい事案が加わった。詳しくは本文。",
    }


def test_standing_moves_use_point_in_time_answer_and_ignore_later_revisions() -> None:
    until = DAY0 + timedelta(hours=20)
    card = _card(
        [
            _rev(1, DAY0 - timedelta(days=3), "opened", "答えA"),
            _rev(2, DAY0 + timedelta(hours=2), "strengthened", "答えB", "high"),
            _rev(3, until + timedelta(hours=5), "weakened", "答えC"),
        ]
    )
    moves, total = standing_moves([card, {"assessed": False}], since=DAY0, until=until)
    assert total == 1
    assert len(moves) == 1
    m = moves[0]
    assert m.answer == "答えB" and m.confidence == "高確度"
    assert m.reason == "新しい事案が加わった"
    assert m.japan


def test_wording_only_revision_is_not_a_move() -> None:
    card = _card(
        [
            _rev(1, DAY0 - timedelta(days=3), "opened", "同じ答え"),
            _rev(2, DAY0 + timedelta(hours=2), "claim_revised", "同じ答え"),
        ]
    )
    moves, _ = standing_moves([card], since=DAY0, until=DAY0 + timedelta(days=1))
    assert moves == ()


# --- confidence / build -----------------------------------------------------


def test_overall_confidence_is_lower_median_and_capped_when_small() -> None:
    js = tuple(j(f"x{i}", f"事案{i}。", conf="high") for i in range(3))
    plan = build_patterns(js, {})
    assert overall_confidence(plan, small_sample=False) == "高確度"
    assert overall_confidence(plan, small_sample=True) == "中確度"
    assert overall_confidence(build_patterns((), {}), small_sample=False) == "低確度"


def test_build_overall_inputs_marks_small_sample_and_comparison() -> None:
    js = (j("a", "アルファで漏えい。"), j("b", "ベータで漏えい。"))
    at = {"a": attrs(countries=JP, kinds=BREACH), "b": attrs(countries=JP, kinds=BREACH)}
    plan = build_patterns(js, at)
    cur = snapshot(js, at, period_start=DAY0, period_end=DAY0 + timedelta(hours=19.5))
    prev = _snap(DAY0 - timedelta(days=1), total=8, keys=(("日本の侵害・情報漏えい", 6),))
    move = StandingMove("問い", "強まった", "理由", "中確度", "答え")
    inp = build_overall_inputs(
        plan=plan,
        current=cur,
        history=(prev,),
        standing=(move,),
        standing_total=9,
        period_type="daily",
        period_label="ラベル",
    )
    assert inp.comparable
    assert inp.small_sample == (cur.total < SMALL_SAMPLE_CASES)
    assert inp.total.word == "減少"
    assert inp.keys[0].label == "日本の侵害・情報漏えい" and inp.keys[0].word == "減少"
    assert inp.japan.previous == 0
    assert inp.has_trend and inp.trend_directions() == frozenset({"down"})
    assert inp.patterns[0].count == 2


def test_region_trend_suppressed_when_known_share_moves() -> None:
    js = (j("a", "アルファで漏えい。"), j("b", "ベータで漏えい。"))
    at = {"a": attrs(countries=JP, kinds=BREACH), "b": attrs(countries=JP, kinds=BREACH)}
    plan = build_patterns(js, at)
    cur = _snap(DAY0, total=10, keys=(("日本の侵害・情報漏えい", 6),), known_country=6)
    prev = _snap(
        DAY0 - timedelta(days=1),
        total=10,
        keys=(("日本の侵害・情報漏えい", 2),),
        known_country=9,
    )
    inp = build_overall_inputs(
        plan=plan,
        current=cur,
        history=(prev,),
        standing=(),
        standing_total=0,
        period_type="daily",
        period_label="ラベル",
    )
    assert inp.comparable
    assert inp.total.previous == 10
    assert all(k.previous is None for k in inp.keys)
    assert inp.japan.previous is None
