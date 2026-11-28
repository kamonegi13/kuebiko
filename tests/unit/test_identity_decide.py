"""群化の 1 経路の判定 (承認を要する形・範囲の除外・組の選び方)。"""

from __future__ import annotations

from src.eventnews.article_scope import ArticleScope
from src.eventnews.identity_decide import (
    REASON_APPROVED,
    REASON_BELOW_TAU,
    REASON_NO_ANCHOR,
    REASON_NO_SCORE,
    REASON_SCOPE_EXCLUDED,
    decide,
    select_pairs,
)

COS = {
    ("c", "m1"): 0.9,
    ("c", "m2"): 0.8,
    ("c", "m3"): 0.7,
    ("c", "r"): 0.95,
    ("x", "m1"): 0.85,
}


def cos_of(a: str, b: str) -> float:
    return COS.get((a, b), COS.get((b, a), 0.1))


def p_of(table: dict[tuple[str, str], float | None]):  # type: ignore[no-untyped-def]
    return lambda a, b: table.get((a, b))


def test_approval_needs_max_over_tau() -> None:
    d = decide(
        ["c"],
        ["m1", "m2"],
        cos_of=cos_of,
        p_same_of=p_of({("c", "m1"): 0.4, ("c", "m2"): 0.8}),
        scopes={},
        tau=0.7,
    )
    assert d.join and d.reason == REASON_APPROVED and d.best_pair == ("c", "m2")
    assert d.p_max == 0.8 and d.complete


def test_below_tau_does_not_join() -> None:
    d = decide(
        ["c"], ["m1"], cos_of=cos_of, p_same_of=p_of({("c", "m1"): 0.69}), scopes={}, tau=0.7
    )
    assert not d.join and d.reason == REASON_BELOW_TAU


def test_multi_scope_candidate_is_excluded() -> None:
    d = decide(
        ["c"],
        ["m1"],
        cos_of=cos_of,
        p_same_of=p_of({("c", "m1"): 0.99}),
        scopes={"c": ArticleScope.MULTI},
        tau=0.5,
    )
    assert not d.join and d.reason == REASON_SCOPE_EXCLUDED


def test_roundup_member_is_not_an_anchor() -> None:
    # 最も近いメンバー r は範囲 none → 錨にしない。残りの m1 で判定する
    pairs = select_pairs(["c"], ["r", "m1"], cos_of=cos_of, scopes={"r": ArticleScope.NONE})
    assert pairs == [("c", "m1")]
    d = decide(
        ["c"],
        ["r"],
        cos_of=cos_of,
        p_same_of=p_of({("c", "r"): 0.99}),
        scopes={"r": ArticleScope.NONE},
        tau=0.5,
    )
    assert not d.join and d.reason == REASON_NO_ANCHOR


def test_top_k_by_cos_and_grouped_by_left() -> None:
    pairs = select_pairs(["c", "x"], ["m1", "m2", "m3"], cos_of=cos_of, scopes={}, top_k=3)
    assert pairs == [("c", "m1"), ("c", "m2"), ("x", "m1")]


def test_missing_scores_are_reported() -> None:
    d = decide(["c"], ["m1", "m2"], cos_of=cos_of, p_same_of=p_of({}), scopes={}, tau=0.5)
    assert not d.join and d.reason == REASON_NO_SCORE and d.n_selected == 2
    d2 = decide(
        ["c"], ["m1", "m2"], cos_of=cos_of, p_same_of=p_of({("c", "m1"): 0.9}), scopes={}, tau=0.5
    )
    assert d2.join and not d2.complete


def test_same_function_serves_merge_path() -> None:
    # 統合 = 吸収側のメンバー × 統合先のメンバー。同じ関数・同じ規則
    d = decide(
        ["c", "x"],
        ["m1"],
        cos_of=cos_of,
        p_same_of=p_of({("c", "m1"): 0.2, ("x", "m1"): 0.9}),
        scopes={"c": ArticleScope.MULTI},
        tau=0.5,
    )
    assert d.join and d.best_pair == ("x", "m1")
