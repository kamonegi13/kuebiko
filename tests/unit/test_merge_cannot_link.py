"""人が戻した統合 (cannot-link) を自動の統合が結び直さない。"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

from src.eventnews import pair_model, pair_shadow
from src.eventnews.merge import MergeLink, VetoedLink, groups_from_links, plan_merges
from src.eventnews.models import MemberArticle
from src.storage.repo_merge_decisions import ACTION_CANNOT_LINK_UNDONE, _veto_action
from src.ui.services import eventnews_merge_job as job
from src.ui.services import one_path_live
from src.ui.services import pair_candidates as v2s

_ITEM_OF = {"a": "A", "b": "B", "c": "C"}
_FIRST = {"A": "1", "B": "2", "C": "3"}


def _link(x: str, y: str) -> MergeLink:
    return MergeLink(x, y, ((x.lower(), y.lower()),))


def _groups(links: list[MergeLink], **kw: Any) -> list[tuple[str, tuple[str, ...]]]:
    got = groups_from_links(item_of=_ITEM_OF, first_seen=_FIRST, links=links, **kw)
    return [(g.target, g.absorbed) for g in got]


def test_direct_link_between_undone_pair_is_blocked_and_recorded() -> None:
    out: list[VetoedLink] = []

    got = _groups([_link("A", "B")], cannot_link={("A", "B")}, cannot_link_out=out)

    assert got == []
    assert len(out) == 1 and out[0].klass == "cannot_link" and out[0].enforced
    assert _veto_action(out[0]) == ACTION_CANNOT_LINK_UNDONE


def test_transitive_join_of_undone_pair_is_prevented_and_higher_probability_wins() -> None:
    links = [_link("A", "B"), _link("B", "C")]
    prob = {("A", "B"): 0.9, ("B", "C"): 0.5}
    out: list[VetoedLink] = []

    def priority(lk: MergeLink) -> float:
        return prob[(lk.item_a, lk.item_b)]

    got = _groups(links, cannot_link={("A", "C")}, link_priority=priority, cannot_link_out=out)
    flipped = _groups(
        links,
        cannot_link={("A", "C")},
        link_priority=lambda lk: 1 - priority(lk),
    )

    assert got == [("A", ("B",))]  # A–B (確率が高い) が残り、B–C は止まる
    assert [(v.item_a, v.item_b) for v in out] == [("B", "C")]
    assert flipped == [("B", ("C",))]


def test_no_undone_pairs_is_byte_identical_to_before() -> None:
    links = [_link("A", "B"), _link("B", "C")]

    base = groups_from_links(item_of=_ITEM_OF, first_seen=_FIRST, links=links)
    with_args = groups_from_links(
        item_of=_ITEM_OF,
        first_seen=_FIRST,
        links=links,
        cannot_link=frozenset(),
        link_priority=lambda lk: -1.0,
        cannot_link_out=[],
    )

    assert base == with_args and [(g.target, g.absorbed) for g in base] == [("A", ("B", "C"))]


def test_plan_merges_blocks_undone_pair_in_the_current_plan() -> None:
    e = frozenset({("actor", "x"), ("cve", "cve-1")})
    arts = {f"{i}{n}": f"I{i}" for i in (1, 2) for n in (1, 2)}
    got = plan_merges(
        item_of=arts,
        first_seen={"I1": "1", "I2": "2"},
        entities=dict.fromkeys(arts, e),
        vectors={a: np.array([1.0, 0.0]) for a in arts},
        cannot_link={("I1", "I2")},
    )
    assert got == []
    assert (
        len(
            plan_merges(
                item_of=arts,
                first_seen={"I1": "1", "I2": "2"},
                entities=dict.fromkeys(arts, e),
                vectors={a: np.array([1.0, 0.0]) for a in arts},
            )
        )
        == 1
    )


def _member(aid: str) -> MemberArticle:
    return MemberArticle(
        article_id=aid,
        title=f"t-{aid}",
        url=f"https://kuebiko.example/{aid}",
        feed_title="F",
        feed_url="",
        host="kuebiko.example",
        importance="medium",
        category="apt",
        status="posted",
        anchor_ts=datetime(2026, 9, 1, tzinfo=UTC),
        summary="s",
        body="b" * 400,
        entities=frozenset({("actor", "x"), ("cve", "cve-1")}),
    )


class _Repo:
    def __init__(self, undone: set[tuple[str, str]]) -> None:
        self.undone = undone

    def list_undone_merge_pairs(self) -> set[tuple[str, str]]:
        return self.undone


def _inputs() -> job.MergeInputs:
    arts = {f"{i}{n}": f"I{i}" for i in (1, 2) for n in (1, 2)}
    members = {a: _member(a) for a in arts}
    records = {
        i: SimpleNamespace(
            state=SimpleNamespace(
                member_ids=tuple(a for a, x in arts.items() if x == i), importance="medium"
            )
        )
        for i in ("I1", "I2")
    }
    return job.MergeInputs(
        item_of=arts,
        first_seen={"I1": "1", "I2": "2"},
        members=members,
        entities={a: m.entities for a, m in members.items()},
        vectors={a: np.array([1.0, 0.0]) for a in arts},
        summary_vectors={},
        records=cast(Any, records),
    )


class _Model:
    def probability(self, features: list[float]) -> float:
        return 0.9

    def joins(self, features: list[float], *, llm_available: bool) -> bool:
        return True


@pytest.fixture
def ml(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setattr(pair_shadow, "is_ml_ready", lambda: True)
    monkeypatch.setattr(pair_model, "load_model", lambda *a, **k: _Model())
    monkeypatch.setattr(job, "load_org_alias", lambda _repo: {})
    monkeypatch.setattr(job, "_frequent_entity_edges", lambda *a, **k: [])

    async def _legacy(_r: Any, p: Any) -> Any:
        return p

    monkeypatch.setattr(job.one_path_live, "plan_or_legacy", _legacy)
    return monkeypatch


def test_plan_for_blocks_undone_pair_only_when_there_is_one(ml: pytest.MonkeyPatch) -> None:
    plain = job.plan_for(cast(Any, _Repo(set())), _inputs())
    blocked = job.plan_for(cast(Any, _Repo({("I1", "I2")})), _inputs())

    assert len(plain.groups) == 1 and plain.cannot_link_blocked == ()
    assert blocked.groups == () and blocked.cannot_link == frozenset({("I1", "I2")})
    assert blocked.cannot_link_blocked and blocked.cannot_link_blocked[0].klass == "cannot_link"


async def test_dry_run_also_blocks(ml: pytest.MonkeyPatch) -> None:
    repo = _Repo({("I1", "I2")})

    async def no_prepare(*_a: object, **_k: object) -> tuple[None, int]:
        return None, 0

    ml.setattr(job, "_prepare_inputs", no_prepare)
    ml.setattr(job, "load_merge_inputs", lambda r: _inputs())

    outcome = await job.merge_and_regenerate(cast(Any, repo), apply=False, regen_limit=0)

    assert outcome.plan.groups == () and outcome.plan.cannot_link_blocked


async def test_one_path_plan_blocks_undone_pair(ml: pytest.MonkeyPatch) -> None:
    from src.eventnews.judge_v2 import ArticleSide

    inputs = _inputs()
    sides = {
        a: ArticleSide(m, inputs.vectors[a], None, "breach", frozenset(), frozenset(), a, False)
        for a, m in inputs.members.items()
    }
    ml.setattr(
        "src.eventnews.judge_v3.load_model",
        lambda *a, **k: SimpleNamespace(
            tau=0.7, probe_model="m", probability=lambda f: float(f[-4])
        ),
    )
    ml.setattr("src.tools.model_tiers.resolve_step_model", lambda *a, **k: "m")
    ml.setattr("src.config_loader.load_app_config", lambda: object())
    ml.setattr(v2s, "_sides", lambda repo, inp: sides)
    ml.setattr(v2s, "_candidates", lambda repo, inp, s: {("11", "21"): "entity"})

    async def fake_v3(new: Any, other: Any, **_k: Any) -> dict[str, float]:
        return {"同一": 0.9, "系統": 0.05, "包含": 0.03, "別": 0.02}

    ml.setattr(one_path_live, "probe_pair_v3", fake_v3)

    class _PRepo:
        def get_pair_probes(self, *a: Any, **k: Any) -> dict[str, Any]:
            return {}

        def put_pair_probes(self, rows: Any) -> int:
            return 0

    free = job.MergePlan(inputs=inputs, org_alias={})
    stopped = job.MergePlan(inputs=inputs, org_alias={}, cannot_link=frozenset({("I1", "I2")}))

    got_free = await one_path_live.plan_one_path_merge(cast(Any, _PRepo()), free)
    got_stopped = await one_path_live.plan_one_path_merge(cast(Any, _PRepo()), stopped)

    assert len(got_free.groups) == 1
    assert got_stopped.groups == () and got_stopped.cannot_link_blocked
    assert got_stopped.one_path_status == "applied"


def test_repo_lists_undone_pairs_once_and_records_cannot_link_action(tmp_path: Any) -> None:
    from src.storage.repo_merge_decisions import MergeDecisionRow
    from src.storage.run_history import RunHistoryRepository

    repo = RunHistoryRepository(db_path=tmp_path / "cl.db")
    now = datetime(2026, 12, 12, tzinfo=UTC)

    def row(target: str, absorbed: str) -> MergeDecisionRow:
        return MergeDecisionRow(
            target_id=target,
            absorbed_id=absorbed,
            run_kind="hourly",
            edges_json="[]",
            edge_count=1,
            rescued=False,
            flags_json="{}",
        )

    repo.record_merge_decisions([row("ev-b", "ev-a"), row("ev-c", "ev-d")], decided_at=now)
    assert repo.list_undone_merge_pairs() == set()  # 戻していなければ空 (従来どおり)
    repo.mark_merge_decisions_undone("ev-a", reason="x", undone_at=now)
    repo.mark_merge_decisions_undone("ev-a", reason="y", undone_at=now)

    assert repo.list_undone_merge_pairs() == {("ev-a", "ev-b")}

    blocked = VetoedLink("ev-a", "ev-c", "cannot_link", "d", 1, True)
    assert repo.record_merge_vetoes([blocked], seen_at=now, mode="undone") == 1
    rows = repo.list_merge_vetoes(since=datetime(2026, 12, 1, tzinfo=UTC))
    assert [r.action for r in rows] == [ACTION_CANNOT_LINK_UNDONE]


def test_cannot_link_record_does_not_overwrite_existing_veto_row(tmp_path: Any) -> None:
    from src.storage.run_history import RunHistoryRepository

    repo = RunHistoryRepository(db_path=tmp_path / "cl2.db")
    now = datetime(2026, 12, 12, tzinfo=UTC)
    since = datetime(2026, 12, 1, tzinfo=UTC)
    focus = VetoedLink("ev-a", "ev-b", "conflict", "別の主体", 2, True)
    repo.record_merge_vetoes([focus], seen_at=now, mode="on")

    repo.record_merge_vetoes(
        [VetoedLink("ev-b", "ev-a", "cannot_link", "戻した", 1, True)], seen_at=now, mode="undone"
    )

    (row,) = repo.list_merge_vetoes(since=since)
    assert row.action == "blocked" and row.klass == "conflict" and row.detail == "別の主体"
    # 逆向き: cannot_link が先でも、後から来た焦点の照合は従来どおり上書きする
    repo.record_merge_vetoes(
        [VetoedLink("ev-c", "ev-d", "cannot_link", "戻した", 1, True)], seen_at=now, mode="undone"
    )
    repo.record_merge_vetoes(
        [VetoedLink("ev-c", "ev-d", "conflict", "x", 1, True)], seen_at=now, mode="on"
    )
    rows = {(r.item_a, r.item_b): r.action for r in repo.list_merge_vetoes(since=since)}
    assert rows[("ev-c", "ev-d")] == "blocked"


def _items(repo: Any, ids: list[str]) -> None:
    now = datetime(2026, 12, 12, tzinfo=UTC)
    for i in ids:
        repo.create_event_item(
            item_id=i,
            origin="live",
            first_reported_at=now,
            last_reported_at=now,
            importance="low",
            when=now,
        )


def _undone_repo(tmp_path: Any, ids: list[str], target: str, absorbed: str) -> Any:
    from src.storage.repo_merge_decisions import MergeDecisionRow
    from src.storage.run_history import RunHistoryRepository

    repo = RunHistoryRepository(db_path=tmp_path / "chain.db")
    _items(repo, ids)
    now = datetime(2026, 12, 12, tzinfo=UTC)
    row = MergeDecisionRow(target, absorbed, "hourly", "[]", 1, False, "{}")
    repo.record_merge_decisions([row], decided_at=now)
    repo.mark_merge_decisions_undone(absorbed, reason="x", undone_at=now)
    return repo


def test_undone_pair_is_mapped_to_current_roots_through_merged_into(tmp_path: Any) -> None:
    repo = _undone_repo(tmp_path, ["T", "A", "R", "Q"], "T", "A")
    assert repo.list_undone_merge_pairs() == {("A", "T")}

    repo.update_event_item("T", {"merged_into": "R"})  # 戻した後に統合先が吸収された
    assert repo.list_undone_merge_pairs() == {("A", "R")}

    repo.update_event_item("A", {"merged_into": "Q"})  # 吸収側も別の事象へ吸収された
    assert repo.list_undone_merge_pairs() == {("Q", "R")}

    repo.update_event_item("Q", {"merged_into": "R"})  # 両端が同じ根になれば捨てる
    assert repo.list_undone_merge_pairs() == set()


def test_unreadable_undone_pairs_skip_a_write_run_but_not_a_dry_run(
    ml: pytest.MonkeyPatch,
) -> None:
    class _Broken:
        def list_undone_merge_pairs(self) -> set[tuple[str, str]]:
            raise RuntimeError("db down")

    strict = job.plan_for(cast(Any, _Broken()), _inputs(), strict_cannot_link=True)
    lenient = job.plan_for(cast(Any, _Broken()), _inputs())

    assert strict.skipped == "cannot_link_unavailable" and strict.groups == ()
    assert len(lenient.groups) == 1 and lenient.cannot_link == frozenset()


async def test_write_run_does_not_merge_when_undone_pairs_unreadable(
    ml: pytest.MonkeyPatch,
) -> None:
    class _Broken:
        def list_undone_merge_pairs(self) -> set[tuple[str, str]]:
            raise RuntimeError("db down")

    async def no_prepare(*_a: object, **_k: object) -> tuple[None, int]:
        return None, 0

    async def regen(*_a: object, **_k: object) -> tuple[Any, int]:
        return SimpleNamespace(generated=0, failed=0, skipped=0, attempted=0), 0

    async def stale(*_a: object, **_k: object) -> dict[str, object]:
        return {}

    def boom(*_a: object, **_k: object) -> Any:
        raise AssertionError("統合してはいけない")

    ml.setattr(job, "_prepare_inputs", no_prepare)
    ml.setattr(job, "load_merge_inputs", lambda r: _inputs())
    ml.setattr(job, "regenerate_pending", regen)
    ml.setattr(job, "run_stale_regen", stale)
    ml.setattr(job, "apply_group_atomically", boom)

    outcome = await job.merge_and_regenerate(cast(Any, _Broken()), apply=True, regen_limit=0)

    assert outcome.plan.skipped == "cannot_link_unavailable" and outcome.applied_groups == 0


def test_unrelated_undone_pairs_leave_groups_and_rows_identical(ml: pytest.MonkeyPatch) -> None:
    plain = job.plan_for(cast(Any, _Repo(set())), _inputs())
    other = job.plan_for(cast(Any, _Repo({("X1", "X2")})), _inputs())

    assert other.groups == plain.groups and other.cannot_link_blocked == ()
    assert other.vetoes == plain.vetoes and other.probas == plain.probas
    rows_plain = job.decision_rows(plain, run_kind="hourly")
    rows_other = job.decision_rows(other, run_kind="hourly")
    assert rows_other == rows_plain


def test_cannot_link_record_only_touches_own_rows(tmp_path: Any) -> None:
    from src.storage.run_history import RunHistoryRepository

    repo = RunHistoryRepository(db_path=tmp_path / "cl3.db")
    now = datetime(2026, 12, 12, tzinfo=UTC)
    later = datetime(2026, 12, 13, tzinfo=UTC)
    since = datetime(2026, 12, 1, tzinfo=UTC)
    own = VetoedLink("ev-a", "ev-b", "cannot_link", "d", 1, True)
    repo.record_merge_vetoes([own], seen_at=now, mode="undone")
    repo.record_merge_vetoes([own], seen_at=later, mode="undone")
    other = VetoedLink("ev-c", "ev-d", "conflict", "x", 1, True)
    repo.record_merge_vetoes([other], seen_at=now, mode="on")
    repo.record_merge_vetoes(
        [VetoedLink("ev-c", "ev-d", "cannot_link", "d", 1, True)], seen_at=later, mode="undone"
    )

    rows = {(r.item_a, r.item_b): r for r in repo.list_merge_vetoes(since=since)}

    assert rows[("ev-a", "ev-b")].times_seen == 2
    assert rows[("ev-c", "ev-d")].times_seen == 1 and rows[("ev-c", "ev-d")].action == "blocked"


async def test_cannot_link_log_carries_route_and_skips_empty(
    ml: pytest.MonkeyPatch,
) -> None:
    from src.ui.services import eventnews_merge_cannot_link as cl

    calls: list[tuple[str, dict[str, Any]]] = []
    ml.setattr(cl, "_log", SimpleNamespace(info=lambda ev, **kw: calls.append((ev, kw))))
    cl.log_cannot_link([VetoedLink("A", "B", "cannot_link", "d", 1, True)], 1, route="current")
    cl.log_cannot_link([], 1, route="one_path")  # 止めたリンクが無ければ出さない

    assert [(e, kw["route"]) for e, kw in calls] == [("eventnews_merge_cannot_link", "current")]
