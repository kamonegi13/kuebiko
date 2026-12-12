"""1 経路の判定を統合の計画にする純粋ロジック (one_path_plan)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.eventnews.hub_split import HUB_SPLIT_CLASS
from src.eventnews.identity_decide import Decision, decide
from src.eventnews.merge import MergeLink, VetoedLink, groups_from_links
from src.eventnews.one_path_plan import (
    closure_gaps,
    edge_gate,
    gate_links,
    merge_links,
    rank_event_pairs,
)


def _join(pair: tuple[str, str]) -> Decision:
    return Decision(True, "approved", p_max=0.9, best_pair=pair, n_scored=1, n_selected=1)


def test_rank_event_pairs_orders_by_best_cos_and_skips_same_item() -> None:
    item_of = {"a1": "A", "a2": "A", "b1": "B", "c1": "C"}
    cos = {("a1", "b1"): 0.7, ("a1", "c1"): 0.9, ("a1", "a2"): 1.0, ("a2", "b1"): 0.8}

    got = rank_event_pairs(cos.keys(), item_of, lambda x, y: cos[(x, y)], limit=10)

    assert got == [("A", "C"), ("A", "B")]


def test_merge_links_only_approved_with_best_pair() -> None:
    decisions = [
        ("E2", "E1", _join(("z", "a"))),
        ("E3", "E1", Decision(False, "below_tau", p_max=0.1, best_pair=("b", "c"))),
        ("E4", "E1", Decision(False, "no_score")),
    ]

    links = merge_links(decisions)

    assert links == [MergeLink("E1", "E2", (("a", "z"),), rescued=False)]


def test_merge_links_edge_gate_drops_far_apart_articles() -> None:
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    gate = edge_gate({"a": t0, "b": t0 + timedelta(days=90)}, timedelta(days=60), None)

    assert merge_links([("E1", "E2", _join(("a", "b")))], edge_ok=gate) == []


def test_gate_links_hub_split_blocks_enforced_pair() -> None:
    links = [MergeLink("E1", "E2", (("a", "b"),)), MergeLink("E1", "E3", (("a", "c"),))]
    splits: list[VetoedLink] = []

    kept = gate_links(
        links,
        hub_split=lambda x, y, rescued: "hub" if y == "E2" else "",
        hub_split_enforce=True,
        hub_split_out=splits,
        link_veto=None,
        veto_enforce=True,
        vetoed_out=None,
    )

    assert [lk.item_b for lk in kept] == ["E3"]
    assert splits[0].klass == HUB_SPLIT_CLASS and splits[0].enforced


def test_focus_veto_blocks_link_and_closure_recheck_splits_group() -> None:
    from src.eventnews.merge import LinkVerdict

    def veto(a: str, b: str) -> LinkVerdict | None:
        return LinkVerdict("conflict", "別の主体") if {a, b} == {"E1", "E3"} else None

    links = [MergeLink("E1", "E2", (("a", "b"),)), MergeLink("E1", "E3", (("a", "c"),))]
    vetoed: list[VetoedLink] = []
    kept = gate_links(
        links,
        hub_split=None,
        hub_split_enforce=False,
        hub_split_out=None,
        link_veto=veto,
        veto_enforce=True,
        vetoed_out=vetoed,
    )
    assert [lk.item_b for lk in kept] == ["E2"] and vetoed[0].enforced

    # 推移で結んだ群 (E1-E2・E2-E3) は、統合先 × 吸収側の照合し直しで E3 が外れる
    chain = [MergeLink("E1", "E2", (("a", "b"),)), MergeLink("E2", "E3", (("b", "c"),))]
    closure: list[VetoedLink] = []
    groups = groups_from_links(
        item_of={"a": "E1", "b": "E2", "c": "E3"},
        first_seen={"E1": "1", "E2": "2", "E3": "3"},
        links=chain,
        link_veto=veto,
        closure_recheck=True,
        closure_enforce=True,
        closure_out=closure,
    )
    assert [(g.target, g.absorbed) for g in groups] == [("E1", ("E2",))]
    assert closure and closure[0].enforced


def test_edge_gate_cve_disjoint_bulletin_and_hub_minor() -> None:
    item_of = {"a": "E1", "b": "E2"}
    ents = {
        "a": frozenset({("cve", "CVE-1")}),
        "b": frozenset({("cve", "CVE-2")}),
    }
    assert edge_gate(None, None, None, item_of=item_of, entities=ents)("a", "b")
    assert not edge_gate(None, None, None, item_of=item_of, entities=ents, cve_disjoint=True)(
        "a", "b"
    )
    many = frozenset({("cve", f"CVE-{i}") for i in range(10)} | {("cve", "CVE-1")})
    bul = {"a": many, "b": frozenset({("cve", "CVE-1")})}
    assert not edge_gate(None, None, None, item_of=item_of, entities=bul, bulletin_bridge=True)(
        "a", "b"
    )


def test_groups_target_is_first_seen_and_closure_gap_counted() -> None:
    item_of = {"a": "E1", "b": "E2", "c": "E3"}
    first_seen = {"E1": "2026-12-01", "E2": "2026-12-02", "E3": "2026-12-03"}
    links = merge_links([("E1", "E2", _join(("a", "b"))), ("E2", "E3", _join(("b", "c")))])

    groups = groups_from_links(item_of=item_of, first_seen=first_seen, links=links)

    assert len(groups) == 1
    assert groups[0].target == "E1" and set(groups[0].absorbed) == {"E2", "E3"}
    assert closure_gaps(groups) == 1  # E1-E3 は直接の承認が無い


def test_partial_scores_join_if_any_at_tau_and_none_means_no_join() -> None:
    scores = {("a1", "b1"): 0.2, ("a2", "b1"): 0.95}

    def cos(a: str, b: str) -> float:
        return 1.0

    def p_of(a: str, b: str) -> float | None:
        return scores.get((a, b))

    joined = decide(["a1", "a2"], ["b1"], cos_of=cos, p_same_of=p_of, scopes={}, tau=0.5)
    none = decide(["a1"], ["b2"], cos_of=cos, p_same_of=p_of, scopes={}, tau=0.5)

    assert joined.join and joined.best_pair == ("a2", "b1")
    assert not none.join and none.reason == "no_score"
