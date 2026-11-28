"""probe の形式 (DECISION_PROBE_GEMMA4_FORMAT) の切替が、しきい値・学習版・キャッシュの版を
同時に替えること。

旗 0 は従来の物 (モデル名のキー・0.3・geo_rescue_model.json・FORM_VERSION) をそのまま使い、旗 1 は
Gemma 4 の形式の物だけを使う (無ければ使わない) ことを固定する。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import src.pipeline.geo_rescue_learned as gl
from src.pipeline import geo_rescue_judge as gj
from src.storage.repo_org_identity import FORM_VERSION, current_form_version
from src.tools import probe_thresholds as pt
from src.tools.model_tiers import Step
from src.tools.probe_format import (
    GEMMA4_FORMAT_ENV,
    PROBE_FORMAT_GEMMA3,
    PROBE_FORMAT_GEMMA4,
    current_probe_format,
    format_key,
)

S26R = "kuebiko-sft:s26r"


@pytest.fixture
def flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(GEMMA4_FORMAT_ENV, raising=False)


@pytest.fixture
def flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(GEMMA4_FORMAT_ENV, "1")


# ---------- 名前とキー ----------


@pytest.mark.usefixtures("flag_off")
def test_flag_off_key_is_model_name() -> None:
    assert current_probe_format() == PROBE_FORMAT_GEMMA3
    assert format_key(f" {S26R} ") == S26R
    assert current_form_version() == FORM_VERSION


@pytest.mark.usefixtures("flag_on")
def test_flag_on_key_has_suffix() -> None:
    assert current_probe_format() == PROBE_FORMAT_GEMMA4
    assert format_key(S26R) == f"{S26R}@gemma4"
    assert format_key(S26R, PROBE_FORMAT_GEMMA3) == S26R
    assert current_form_version() == f"{FORM_VERSION}@gemma4"


# ---------- しきい値の表 ----------


def _table(tmp_path: Path) -> Path:
    p = tmp_path / "t.json"
    p.write_text(
        json.dumps(
            {
                S26R: {"thin_body_judge": {"main": 0.4}},
                f"{S26R}@gemma4": {"thin_body_judge": {"main": 0.02}},
            }
        ),
        encoding="utf-8",
    )
    return p


@pytest.mark.usefixtures("flag_off")
def test_threshold_flag_off_reads_model_entry(tmp_path: Path) -> None:
    path = _table(tmp_path)
    got = pt.effective_threshold(Step.THIN_BODY_JUDGE, fallback=0.9, model=S26R, path=path)
    assert got == 0.4


@pytest.mark.usefixtures("flag_on")
def test_threshold_flag_on_reads_format_entry(tmp_path: Path) -> None:
    path = _table(tmp_path)
    got = pt.effective_threshold(Step.THIN_BODY_JUDGE, fallback=0.9, model=S26R, path=path)
    assert got == 0.02


@pytest.mark.usefixtures("flag_on")
def test_threshold_flag_on_without_format_entry_is_none(tmp_path: Path) -> None:
    path = _table(tmp_path)
    got = pt.effective_threshold(Step.PIR_FOCUS_CLAIM_JUDGE, fallback=0.9, model=S26R, path=path)
    assert got is None  # 形式の違う項 (Gemma 3) には落ちない


def test_production_table_has_gemma4_thin_entry_for_s26r() -> None:
    table = pt.load_thresholds()
    assert "main" in table[f"{S26R}@gemma4"]["thin_body_judge"]
    assert table[S26R]["thin_body_judge"]["main"] == pytest.approx(0.4073334000459302)


# ---------- 地政学の救済の問いのしきい値 ----------


@pytest.mark.usefixtures("flag_off")
def test_geo_threshold_flag_off_unchanged() -> None:
    assert gj.threshold_for_model(S26R) == 0.3
    assert gj.threshold_for_model("gemma4:26b") == gj.GEO_JUDGE_THRESHOLD


@pytest.mark.usefixtures("flag_on")
def test_geo_threshold_flag_on_uses_gemma4_entry() -> None:
    assert gj.threshold_for_model(S26R) == gj.GEO_JUDGE_THRESHOLD_BY_MODEL_GEMMA4[S26R]
    assert gj.threshold_for_model("gemma4:26b") == gj.GEO_JUDGE_THRESHOLD


# ---------- 学習版 ----------


def _model_json(tmp_path: Path, name: str, **over: Any) -> Path:
    n = len(gl.FEATURE_NAMES)
    raw: dict[str, Any] = {
        "version": 1,
        "feature_names": list(gl.FEATURE_NAMES),
        "scale": [1.0] * n,
        "embedding_dim": 2,
        "coef": [0.0] * (2 + n),
        "intercept": 0.0,
        "threshold": 0.5,
        "probe_model": S26R,
        "embedding_model": "snowflake-arctic-embed2",
        **over,
    }
    p = tmp_path / name
    p.write_text(json.dumps(raw), encoding="utf-8")
    return p


@pytest.mark.usefixtures("flag_off")
def test_learned_without_format_field_is_gemma3_and_loads_with_flag_off(tmp_path: Path) -> None:
    model = gl.load_model(_model_json(tmp_path, "a.json"))
    assert model is not None and model.probe_format == PROBE_FORMAT_GEMMA3


@pytest.mark.usefixtures("flag_on")
def test_learned_gemma3_model_rejected_with_flag_on(tmp_path: Path) -> None:
    assert gl.load_model(_model_json(tmp_path, "a.json")) is None


@pytest.mark.usefixtures("flag_off")
def test_learned_gemma4_model_rejected_with_flag_off(tmp_path: Path) -> None:
    path = _model_json(tmp_path, "b.json", probe_format=PROBE_FORMAT_GEMMA4)
    assert gl.load_model(path) is None


@pytest.mark.usefixtures("flag_on")
def test_learned_default_path_follows_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    g3 = _model_json(tmp_path, "g3.json", threshold=0.4)
    g4 = _model_json(tmp_path, "g4.json", threshold=0.3, probe_format=PROBE_FORMAT_GEMMA4)
    monkeypatch.setitem(gl.MODEL_PATH_BY_FORMAT, PROBE_FORMAT_GEMMA3, g3)
    monkeypatch.setitem(gl.MODEL_PATH_BY_FORMAT, PROBE_FORMAT_GEMMA4, g4)
    model = gl.load_model()
    assert model is not None and model.threshold == 0.3
    monkeypatch.delenv(GEMMA4_FORMAT_ENV)
    model = gl.load_model()
    assert model is not None and model.threshold == 0.4


def test_shipped_models_carry_their_format() -> None:
    for fmt, path in gl.MODEL_PATH_BY_FORMAT.items():
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert raw.get("probe_format", PROBE_FORMAT_GEMMA3) == fmt
