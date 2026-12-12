"""EVENTNEWS_ONE_PATH が未設定・0・shadow・不明な値のとき、統合の出力は今と同じ。"""

from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from src.eventnews.merge import MergeGroup, MergeLink
from src.ui.services import eventnews_merge_job as job
from src.ui.services import one_path_live
from src.ui.services.eventnews_merge_flags import merge_flag_snapshot

_BASE_KEYS = {
    "cve_gate",
    "bulletin_bridge_gate",
    "hub_gate",
    "report_period_gate",
    "frequent",
    "singleton_rescue",
    "real_kind",
    "max_gap_days",
    "min_edges",
    "focus_gate",
    "hub_split",
    "frequent_recent",
}


def _plan() -> job.MergePlan:
    link = MergeLink("E1", "E2", (("a", "b"),))
    inputs = job.MergeInputs(
        item_of={"a": "E1", "b": "E2"},
        first_seen={"E1": "1", "E2": "2"},
        members={},
        entities={},
        vectors={"a": np.array([1.0, 0.0]), "b": np.array([1.0, 0.0])},
        summary_vectors={},
        records={
            i: SimpleNamespace(state=SimpleNamespace(member_ids=(a,), importance="low"))  # type: ignore[misc]
            for i, a in (("E1", "a"), ("E2", "b"))
        },
    )
    return job.MergePlan(
        groups=(MergeGroup("E1", ("E2",), (link,)),),
        inputs=inputs,
        probas={("a", "b"): 0.8},
        org_alias={},
    )


def _explode(*_a: Any, **_k: Any) -> Any:
    raise AssertionError("one_path_live は旗 0・shadow・不明な値では呼ばれない")


@pytest.mark.parametrize("raw", [None, "0", "shadow", "on", "true", ""])
async def test_non_one_values_leave_plan_rows_and_snapshot_unchanged(
    monkeypatch: pytest.MonkeyPatch, raw: str | None
) -> None:
    if raw is None:
        monkeypatch.delenv(one_path_live.MODE_ENV, raising=False)
    else:
        monkeypatch.setenv(one_path_live.MODE_ENV, raw)
    plan = _plan()

    async def fake_prepare(*_a: object, **_k: object) -> tuple[None, int]:
        return None, 0

    monkeypatch.setattr(job, "_prepare_inputs", fake_prepare)
    monkeypatch.setattr(job, "plan_for", lambda *_a, **_k: plan)
    monkeypatch.setattr(one_path_live, "plan_one_path_merge", _explode)
    monkeypatch.setattr(one_path_live, "plan_or_legacy", _explode)

    outcome = await job.merge_and_regenerate(object(), apply=False, regen_limit=0)  # type: ignore[arg-type]

    assert outcome.plan is plan
    assert plan.edge_source == "ml"
    assert set(merge_flag_snapshot()) == _BASE_KEYS
    rows = job.decision_rows(plan, run_kind="hourly")
    assert rows and "one_path" not in json.loads(rows[0].flags_json)
    assert json.loads(rows[0].edges_json)[0]["source"] == "ml"


async def test_apply_with_flag_one_uses_the_one_path_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(one_path_live.MODE_ENV, "1")
    legacy, replaced = _plan(), _plan()
    seen: list[Any] = []

    async def fake_prepare(*_a: object, **_k: object) -> tuple[None, int]:
        return None, 0

    async def fake_one_path(repo: Any, plan: Any) -> Any:
        seen.append(plan)
        return replaced

    async def fake_regen(*_a: object, **_k: object) -> tuple[Any, int]:
        stats = SimpleNamespace(generated=0, failed=0, skipped=0, attempted=0)
        return stats, 0

    async def fake_stale(*_a: object, **_k: object) -> dict[str, object]:
        return {}

    applied: list[Any] = []

    def fake_apply(repo: Any, plan: Any, group: Any, now: datetime, *, run_kind: str) -> Any:
        applied.append(plan)
        return 1, 0

    monkeypatch.setattr(job, "_prepare_inputs", fake_prepare)
    monkeypatch.setattr(job, "plan_for", lambda *_a, **_k: legacy)
    monkeypatch.setattr(one_path_live, "plan_or_legacy", fake_one_path)
    monkeypatch.setattr(job, "regenerate_pending", fake_regen)
    monkeypatch.setattr(job, "run_stale_regen", fake_stale)
    monkeypatch.setattr(job, "apply_group_atomically", fake_apply)

    outcome = await job.merge_and_regenerate(object(), apply=True, regen_limit=1)  # type: ignore[arg-type]

    assert seen == [legacy] and applied == [replaced] and outcome.plan is replaced


async def test_dry_run_with_flag_one_returns_one_path_plan_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """旗 1 の dry-run は 1 経路の計画を返す (確かめ用)。統合・判断記録・本文の再生成は書かない。

    問いの確率のキャッシュ (event_pair_probe) への書き込みは意図したもの (影の記録と同じで、
    計画の計算に含まれる。コーディネータの決定 12-12)。このテストは計画の計算を差し替えている。
    """
    monkeypatch.setenv(one_path_live.MODE_ENV, "1")
    legacy, replaced = _plan(), _plan()

    async def fake_prepare(*_a: object, **_k: object) -> tuple[None, int]:
        return None, 0

    async def fake_one_path(repo: Any, plan: Any) -> Any:
        return replaced

    monkeypatch.setattr(job, "_prepare_inputs", fake_prepare)
    monkeypatch.setattr(job, "plan_for", lambda *_a, **_k: legacy)
    monkeypatch.setattr(one_path_live, "plan_or_legacy", fake_one_path)
    monkeypatch.setattr(job, "apply_group_atomically", _explode)
    monkeypatch.setattr(job, "regenerate_pending", _explode)
    monkeypatch.setattr(job, "record_vetoes", _explode)

    outcome = await job.merge_and_regenerate(object(), apply=False, regen_limit=1)  # type: ignore[arg-type]

    assert outcome.plan is replaced
    assert outcome.applied_groups == 0 and outcome.regenerated == 0
