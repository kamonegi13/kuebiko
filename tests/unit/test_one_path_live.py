"""EVENTNEWS_ONE_PATH=1 (段 1 = 統合のみ) の本番の判断 (one_path_live)。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from src.eventnews.judge_v2 import ArticleSide
from src.eventnews.models import MemberArticle
from src.ui.services import eventnews_merge_job as job
from src.ui.services import one_path_common, one_path_live
from src.ui.services import pair_judge_v2_shadow as v2s
from src.ui.services.eventnews_merge_decisions import SOURCE_ONE_PATH

NOW = datetime(2026, 12, 12, 3, 0, tzinfo=UTC)
MODEL_NAME = "kuebiko-sft:s26r"


def _member(aid: str, hours_ago: float, kind: str = "") -> MemberArticle:
    return MemberArticle(
        article_id=aid,
        title=f"見出し{aid}",
        url=f"https://kuebiko.example/{aid}",
        feed_title="媒体",
        feed_url="",
        host="kuebiko.example",
        importance="medium",
        category="breach",
        status="posted",
        anchor_ts=NOW - timedelta(hours=hours_ago),
        summary=f"要約{aid}。",
        body="",
        entities=frozenset(),
        kind=kind,
    )


def _side(
    aid: str, hours_ago: float, kind: str = "breach", vec: np.ndarray | None = None
) -> ArticleSide:
    v = np.array([1.0, 0.0], dtype=np.float32) if vec is None else vec
    return ArticleSide(
        _member(aid, hours_ago, kind), v, None, kind, frozenset(), frozenset(), aid, False
    )


def _spread(n: int) -> dict[str, ArticleSide]:
    """c0..c{n-1} は互いに直交、m は c0・c1 とだけ cos 0.71 (本文の近傍の候補を増やさない)。"""
    eye = np.eye(8, dtype=np.float32)
    sides = {f"c{i}": _side(f"c{i}", 1, vec=eye[i]) for i in range(n)}
    sides["m"] = _side("m", 5, vec=(eye[0] + eye[1]) / np.sqrt(2.0))
    return sides


@dataclass
class _Repo:
    probes: list[Any] = field(default_factory=list)

    def get_pair_probes(self, keys: Any, *, question_version: str, model: str) -> dict[str, Any]:
        return {}

    def put_pair_probes(self, rows: Any) -> int:
        self.probes.extend(rows)
        return len(rows)


class _Model:
    tau = 0.7
    probe_model = MODEL_NAME

    def probability(self, f: list[float]) -> float:
        return float(f[-4])  # p_v3_同一


def _inputs(sides: dict[str, ArticleSide], item_of: dict[str, str]) -> job.MergeInputs:
    items: dict[str, list[str]] = {}
    for a, i in item_of.items():
        items.setdefault(i, []).append(a)
    records = {
        i: SimpleNamespace(state=SimpleNamespace(member_ids=tuple(ids), importance="medium"))
        for i, ids in items.items()
    }
    return job.MergeInputs(
        item_of=item_of,
        first_seen={i: f"2026-12-0{n + 1}" for n, i in enumerate(sorted(items))},
        members={a: s.member for a, s in sides.items()},
        entities={},
        vectors={a: s.vector for a, s in sides.items()},
        summary_vectors={},
        records=records,  # type: ignore[arg-type]
    )


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("EVENTNEWS_MERGE_FOCUS_GATE", "off")
    monkeypatch.setenv("EVENTNEWS_MERGE_HUB_SPLIT", "0")
    monkeypatch.delenv("EVENTNEWS_MERGE_CLOSURE_RECHECK", raising=False)
    monkeypatch.setattr("src.eventnews.judge_v3.load_model", lambda *a, **k: _Model())
    monkeypatch.setattr("src.tools.model_tiers.resolve_step_model", lambda *a, **k: MODEL_NAME)
    monkeypatch.setattr("src.config_loader.load_app_config", lambda: object())
    return monkeypatch


def _wire(
    mp: pytest.MonkeyPatch, sides: dict[str, ArticleSide], cands: dict[tuple[str, str], str]
) -> None:
    mp.setattr(v2s, "_sides", lambda repo, inp: sides)
    mp.setattr(v2s, "_candidates", lambda repo, inp, s: cands)


def _two_events() -> tuple[dict[str, ArticleSide], job.MergePlan]:
    sides = {"c": _side("c", 1), "m": _side("m", 5), "x": _side("x", 6, "roundup")}
    inputs = _inputs(sides, {"c": "E2", "m": "E1", "x": "E3"})
    return sides, job.MergePlan(inputs=inputs, groups=(), org_alias={})


def test_mode_and_scope_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    for raw, want in (("1", "1"), ("shadow", "shadow"), ("on", "0"), ("true", "0"), ("", "0")):
        monkeypatch.setenv(one_path_live.MODE_ENV, raw)
        assert one_path_live.mode() == want
    monkeypatch.delenv(one_path_live.MODE_ENV, raising=False)
    assert one_path_live.mode() == "0"
    monkeypatch.setenv(one_path_live.SCOPE_ENV, "all")
    assert one_path_live.scope() == "all"
    monkeypatch.setenv(one_path_live.SCOPE_ENV, "bogus")
    assert one_path_live.scope() == "merge"


async def test_approved_pair_becomes_group_with_one_path_source(env: pytest.MonkeyPatch) -> None:
    sides, legacy = _two_events()
    _wire(env, sides, {("c", "m"): "entity", ("c", "x"): "knn"})

    async def fake_v3(new: Any, other: Any, **_k: Any) -> dict[str, float]:
        return {"同一": 0.9, "系統": 0.05, "包含": 0.03, "別": 0.02}

    env.setattr(one_path_live, "probe_pair_v3", fake_v3)

    plan = await one_path_live.plan_one_path_merge(_Repo(), legacy)  # type: ignore[arg-type]

    assert [(g.target, g.absorbed) for g in plan.groups] == [("E1", ("E2",))]  # E3 はまとめ記事
    assert plan.edge_source == SOURCE_ONE_PATH
    assert plan.probas[("c", "m")] == pytest.approx(0.9)
    rows = job.decision_rows(plan, run_kind="hourly")
    assert rows and json.loads(rows[0].flags_json)["one_path"] == "1"
    assert json.loads(rows[0].edges_json)[0]["source"] == SOURCE_ONE_PATH


async def test_probe_failure_is_not_scored_and_pair_not_joined(env: pytest.MonkeyPatch) -> None:
    sides = _spread(6)
    item_of = {f"c{i}": f"E{i + 2}" for i in range(6)} | {"m": "E1"}
    legacy = job.MergePlan(inputs=_inputs(sides, item_of), groups=(), org_alias={})
    _wire(env, sides, {("c0", "m"): "entity", ("c1", "m"): "entity"})
    calls: list[str] = []

    async def fake_v3(new: Any, other: Any, **_k: Any) -> dict[str, float] | None:
        calls.append(new.title)
        return None if new.title == "見出しc0" else {"同一": 0.9, "系統": 0, "包含": 0, "別": 0}

    env.setattr(one_path_live, "probe_pair_v3", fake_v3)

    plan = await one_path_live.plan_one_path_merge(_Repo(), legacy)  # type: ignore[arg-type]

    assert [(g.target, g.absorbed) for g in plan.groups] == [("E1", ("E3",))]  # c0 は結ばない
    assert ("c0", "m") not in plan.probas and ("c1", "m") in plan.probas


async def test_high_failure_rate_falls_back_to_legacy(env: pytest.MonkeyPatch) -> None:
    sides = _spread(6)
    item_of = {f"c{i}": f"E{i + 2}" for i in range(6)} | {"m": "E1"}
    legacy = job.MergePlan(inputs=_inputs(sides, item_of), groups=(), org_alias={})
    _wire(env, sides, {(f"c{i}", "m"): "entity" for i in range(6)})

    async def fail(new: Any, other: Any, **_k: Any) -> None:
        return None

    env.setattr(one_path_live, "probe_pair_v3", fail)

    plan = await one_path_live.plan_one_path_merge(_Repo(), legacy)  # type: ignore[arg-type]

    assert plan is legacy and plan.edge_source == "ml"


async def test_model_mismatch_and_missing_model_fall_back(env: pytest.MonkeyPatch) -> None:
    _, legacy = _two_events()
    env.setattr("src.tools.model_tiers.resolve_step_model", lambda *a, **k: "other-model")
    assert await one_path_live.plan_one_path_merge(_Repo(), legacy) is legacy  # type: ignore[arg-type]
    env.setattr("src.eventnews.judge_v3.load_model", lambda *a, **k: None)
    assert await one_path_live.plan_one_path_merge(_Repo(), legacy) is legacy  # type: ignore[arg-type]


async def test_probe_budget_is_respected(env: pytest.MonkeyPatch) -> None:
    sides = _spread(5)
    item_of = {f"c{i}": f"E{i + 2}" for i in range(5)} | {"m": "E1"}
    legacy = job.MergePlan(inputs=_inputs(sides, item_of), groups=(), org_alias={})
    _wire(env, sides, {(f"c{i}", "m"): "entity" for i in range(5)})
    env.setattr(one_path_common, "PROBE_PAIRS_PER_RUN", 2)
    asked: list[str] = []

    async def fake_v3(new: Any, other: Any, **_k: Any) -> dict[str, float]:
        asked.append(new.title)
        return {"同一": 0.9, "系統": 0, "包含": 0, "別": 0}

    env.setattr(one_path_live, "probe_pair_v3", fake_v3)

    await one_path_live.plan_one_path_merge(_Repo(), legacy)  # type: ignore[arg-type]

    assert len(asked) == 2


async def test_plan_or_legacy_swallows_errors(env: pytest.MonkeyPatch) -> None:
    _, legacy = _two_events()

    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("x")

    env.setattr(v2s, "_sides", boom)

    assert await one_path_live.plan_or_legacy(_Repo(), legacy) is legacy  # type: ignore[arg-type]
