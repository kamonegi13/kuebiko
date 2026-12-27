"""地政学の救済の学習版の部品・配線のテスト。

特徴量・JSON の読み込み・確率は純粋関数。影の記録が本番の出力 (行・判定) を変えないことを固定する。
Ollama・PG には触らない。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import src.pipeline.geo_rescue_learned as gl


@pytest.fixture(autouse=True)
def _legacy_flag_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECISION_PROBE_GEMMA4_FORMAT", "0")


EMB_DIM = 3


def _model_json(**over: Any) -> dict[str, Any]:
    n = len(gl.FEATURE_NAMES)
    base: dict[str, Any] = {
        "version": 1,
        "feature_names": list(gl.FEATURE_NAMES),
        "scale": [1.0] * n,
        "embedding_dim": EMB_DIM,
        "coef": [0.0] * (EMB_DIM + n),
        "intercept": 0.0,
        "threshold": 0.5,
        "probe_model": "kuebiko-sft:s26r",
        "embedding_model": "snowflake-arctic-embed2",
        "cv": {"recall": 0.85, "false_rescue": 0.15},
    }
    return {**base, **over}


def _write(tmp_path: Path, **over: Any) -> Path:
    p = tmp_path / "m.json"
    p.write_text(json.dumps(_model_json(**over)), encoding="utf-8")
    return p


def test_build_features_matches_training_layout() -> None:
    v = gl.build_features(
        pir="medium",
        flat="low",
        cues=["nation:RU", "war:ukraine", "cyber_geo:x"],
        p_qw=0.25,
        p_qc=None,
        p_qd=0.75,
        is_summary=True,
    )
    assert len(v) == len(gl.FEATURE_NAMES)
    d = dict(zip(gl.FEATURE_NAMES, v, strict=True))
    assert d["pir"] == 1 and d["flat"] == 0 and d["n_cues"] == 3
    assert d["has_cyber_geo_cue"] == 1
    assert d["cue_nation"] == 1 and d["cue_war"] == 1 and d["cue_theatre"] == 0
    assert d["qw"] == 0.25 and d["qc"] == 0.0 and d["qd"] == 0.75  # None は 0
    assert d["is_summary"] == 1


def test_build_features_unknown_levels_are_zero() -> None:
    v = gl.build_features(
        pir="error", flat="error", cues=[], p_qw=None, p_qc=None, p_qd=None, is_summary=False
    )
    assert set(v) == {0.0}


def test_load_model_and_predict(tmp_path: Path) -> None:
    n = len(gl.FEATURE_NAMES)
    coef = [1.0, 0.0, 0.0] + [0.0] * n
    model = gl.load_model(_write(tmp_path, coef=coef, intercept=-1.0))
    assert model is not None
    feats = tuple(0.0 for _ in range(n))
    assert gl.predict_proba(model, np.array([1.0, 5.0, 5.0]), feats) == pytest.approx(0.5)
    assert gl.predict_proba(model, np.array([3.0, 0.0, 0.0]), feats) > 0.5


def test_predict_applies_scale(tmp_path: Path) -> None:
    n = len(gl.FEATURE_NAMES)
    scale = [1.0] * n
    scale[0] = 2.0  # pir
    coef = [0.0] * EMB_DIM + [2.0] + [0.0] * (n - 1)
    model = gl.load_model(_write(tmp_path, scale=scale, coef=coef))
    assert model is not None
    feats = (2.0,) + (0.0,) * (n - 1)
    assert gl.predict_proba(model, np.zeros(EMB_DIM), feats) == pytest.approx(
        1 / (1 + np.exp(-2.0))
    )


def test_load_model_missing_returns_none(tmp_path: Path) -> None:
    assert gl.load_model(tmp_path / "nope.json") is None


@pytest.mark.parametrize(
    "over",
    [{"coef": [0.0]}, {"scale": [1.0]}, {"feature_names": ["x"]}, {"threshold": "a"}],
)
def test_load_model_rejects_inconsistent_json(tmp_path: Path, over: dict[str, Any]) -> None:
    assert gl.load_model(_write(tmp_path, **over)) is None


def test_embedding_input_matches_training() -> None:
    assert gl.embedding_input("T", "x" * 5000) == ("T\n" + "x" * 5000)[:2000]
    assert gl.embedding_input(None, None) == "\n"
