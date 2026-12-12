"""群化の 1 経路の判定の影の記録 (EVENTNEWS_ONE_PATH)。旗 0 は何もしない・群化の出力を変えない。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pytest

from src.eventnews.judge_v2 import ArticleSide
from src.eventnews.models import MemberArticle
from src.eventnews.pair_probe_v3 import QUESTION_VERSION_V3
from src.storage.repo_pair_judge_v2 import PairProbeRow
from src.ui.services import one_path_shadow as ops
from src.ui.services import pair_judge_v2_shadow as v2s

NOW = datetime.now(UTC)


class _Explode:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"旗 0 で repo に触れた: {name}")


async def test_flag_off_touches_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ops.MODE_ENV, raising=False)
    assert await ops.run_one_path_shadow(_Explode(), _Explode()) == {"skipped": "flag_off"}  # type: ignore[arg-type]
    monkeypatch.setenv(ops.MODE_ENV, "on")  # 未知の値も 0
    assert ops.mode() == "0"
    monkeypatch.setenv(ops.MODE_ENV, "1")
    assert ops.mode() == "1"
    assert await ops.run_one_path_shadow(_Explode(), _Explode()) == {"skipped": "applied"}  # type: ignore[arg-type]


async def test_model_missing_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ops.MODE_ENV, "shadow")
    monkeypatch.setattr("src.eventnews.judge_v3.load_model", lambda *a, **k: None)
    assert await ops.run_one_path_shadow(_Explode(), object()) == {"skipped": "model_missing"}  # type: ignore[arg-type]


@dataclass(frozen=True)
class _G:
    target: str
    absorbed: tuple[str, ...]


def test_plan_decisions_hourly_and_merge() -> None:
    item_of = {"c": "E1", "m": "E2", "o": "E3", "p": "E4"}
    members = {"E1": ["c"], "E2": ["m"], "E3": ["o"], "E4": ["p"]}
    rows, merges = ops.plan_decisions(
        recent={"c"},
        candidates=[("c", "m"), ("o", "p")],
        item_of=item_of,
        members=members,
        production_merges=ops._production_merges([_G("E3", ("E4",))]),
    )
    assert ("hourly", "c", "E2") in rows and ("hourly", "c", "E1") in rows
    assert ("merge", "E1", "E2") in rows and ("merge", "E3", "E4") in rows
    assert merges[0] == ("E3", "E4")  # 本番の統合を先に
    assert not any(r[0] == "hourly" and r[1] in ("o", "p") for r in rows)


def _member(aid: str, ts: datetime, kind: str = "") -> MemberArticle:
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
        anchor_ts=ts,
        summary=f"要約{aid}。",
        body="",
        entities=frozenset(),
        kind=kind,
    )


@dataclass
class _Repo:
    probes: list[PairProbeRow] = field(default_factory=list)

    def get_pair_probes(self, keys: Any, *, question_version: str, model: str) -> dict[str, Any]:
        return {}

    def put_pair_probes(self, rows: Any) -> int:
        self.probes.extend(rows)
        return len(rows)


@dataclass(frozen=True)
class _Inputs:
    item_of: dict[str, str]


class _Model:
    tau = 0.7
    probe_model = "kuebiko-sft:s26r"

    def probability(self, f: list[float]) -> float:
        return float(f[-4])  # p_v3_同一


async def test_shadow_records_side_by_side(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ops.MODE_ENV, "shadow")
    v = np.array([1.0, 0.0], dtype=np.float32)
    sides = {
        "c": ArticleSide(
            _member("c", NOW), v, None, "breach", frozenset(), frozenset(), "c", False
        ),
        "m": ArticleSide(
            _member("m", NOW - timedelta(hours=5)),
            v,
            None,
            "breach",
            frozenset(),
            frozenset(),
            "m",
            False,
        ),
        "m2": ArticleSide(
            _member("m2", NOW - timedelta(hours=6)),
            v,
            None,
            "breach",
            frozenset(),
            frozenset(),
            "m2",
            False,
        ),
        "r": ArticleSide(
            _member("r", NOW - timedelta(hours=7), "roundup"),
            v,
            None,
            "roundup",
            frozenset(),
            frozenset(),
            "r",
            False,
        ),
    }
    inputs = _Inputs({"c": "E1", "m": "E2", "m2": "E2", "r": "E3"})
    monkeypatch.setattr("src.eventnews.judge_v3.load_model", lambda *a, **k: _Model())
    monkeypatch.setattr(v2s, "_sides", lambda repo, inp: sides)
    monkeypatch.setattr(
        v2s, "_candidates", lambda repo, inp, s: {("c", "m"): "entity", ("c", "r"): "knn"}
    )
    monkeypatch.setattr(
        "src.tools.model_tiers.resolve_step_model", lambda *a, **k: "kuebiko-sft:s26r"
    )
    monkeypatch.setattr("src.config_loader.load_app_config", lambda: object())
    asked: list[tuple[str, str]] = []

    async def fake_v3(new: Any, other: Any, **_k: Any) -> dict[str, float]:
        asked.append((new.title, other.title))
        return {"同一": 0.9, "系統": 0.05, "包含": 0.03, "別": 0.02}

    monkeypatch.setattr(ops, "probe_pair_v3", fake_v3)
    logged: list[dict[str, Any]] = []
    monkeypatch.setattr(
        ops,
        "_log_decision",
        lambda path, left, right, prod, d: logged.append(
            {
                "path": path,
                "left": left,
                "right": right,
                "prod": prod,
                "join": d.join,
                "reason": d.reason,
            }
        ),
    )
    repo = _Repo()
    out = await ops.run_one_path_shadow(repo, inputs)  # type: ignore[arg-type]
    # c → E2 (本番は結んでいない) を新しい判定は結ぶ。まとめ記事 r の事象 E3 は錨にならない
    assert {
        "path": "hourly",
        "left": "c",
        "right": "E2",
        "prod": False,
        "join": True,
        "reason": "approved",
    } in logged
    assert not any(x["right"] == "E3" and x["join"] for x in logged)
    assert isinstance(out["only_one_path"], int) and out["only_one_path"] >= 1
    # 新しい記事 (c) が記事A
    assert ("見出しc", "見出しm") in asked and not any(b == "見出しc" for _, b in asked)
    assert repo.probes and repo.probes[0].question_version == QUESTION_VERSION_V3


def test_shipped_v3_model_loads_with_code_names() -> None:
    from src.eventnews import judge_v3

    judge_v3.load_model.cache_clear()
    m = judge_v3.load_model()
    assert m is not None and m.feature_names == judge_v3.FEATURE_NAMES_V3
    assert 0.0 < m.tau < 1.0 and m.probe_model == "kuebiko-sft:s26r"
    assert 0.0 <= m.probability([0.5] * len(m.feature_names)) <= 1.0
