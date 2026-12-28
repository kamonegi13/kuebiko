"""probe の形式 (DECISION_PROBE_GEMMA4_FORMAT) の切替が、しきい値・学習版・キャッシュの版を
同時に替えること。

旗 0 は従来の物 (モデル名のキー・0.3・geo_rescue_model.json・FORM_VERSION) をそのまま使い、旗 1 は
Gemma 4 の形式の物だけを使う (無ければ使わない) ことを固定する。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import ollama
import pytest

import src.pipeline.geo_rescue_learned as gl
from src.pipeline import geo_rescue_judge as gj
from src.storage.repo_org_identity import FORM_VERSION, current_form_version
from src.tools import decision_probe as dp
from src.tools import probe_thresholds as pt
from src.tools.model_tiers import Step, invalidate_model_tiers_cache
from src.tools.probe_format import (
    GEMMA4_FORMAT_ENV,
    GEMMA4_FORMAT_STEPS,
    PROBE_FORMAT_GEMMA3,
    PROBE_FORMAT_GEMMA4,
    current_probe_format,
    format_key,
    probe_format_for,
)

S26R = "kuebiko-sft:s26r"


@pytest.fixture(autouse=True)
def _legacy_flag_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(GEMMA4_FORMAT_ENV, "0")
    monkeypatch.setenv("DEDUP_PAIR_PROBE_QUESTION", "v2")


@pytest.fixture
def flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(GEMMA4_FORMAT_ENV, "0")


@pytest.fixture
def flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(GEMMA4_FORMAT_ENV, "1")


# ---------- 名前とキー ----------


@pytest.mark.usefixtures("flag_off")
def test_flag_off_key_is_model_name() -> None:
    assert current_probe_format() == PROBE_FORMAT_GEMMA3
    assert probe_format_for(Step.THIN_BODY_JUDGE) == PROBE_FORMAT_GEMMA3
    assert format_key(f" {S26R} ", PROBE_FORMAT_GEMMA3) == S26R
    assert current_form_version(model=S26R) == f"{FORM_VERSION}#{S26R}"


@pytest.mark.usefixtures("flag_on")
def test_flag_on_key_has_suffix() -> None:
    assert current_probe_format() == PROBE_FORMAT_GEMMA4
    assert probe_format_for(Step.THIN_BODY_JUDGE) == PROBE_FORMAT_GEMMA4
    assert format_key(S26R, PROBE_FORMAT_GEMMA4) == f"{S26R}@gemma4"
    assert format_key(S26R, PROBE_FORMAT_GEMMA3) == S26R
    assert current_form_version(model=S26R) == f"{FORM_VERSION}@gemma4#{S26R}"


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
    monkeypatch.setenv(GEMMA4_FORMAT_ENV, "0")
    model = gl.load_model()
    assert model is not None and model.threshold == 0.4


def test_shipped_models_carry_their_format() -> None:
    for fmt, path in gl.MODEL_PATH_BY_FORMAT.items():
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert raw.get("probe_format", PROBE_FORMAT_GEMMA3) == fmt


# ---------- 判定ごとの形式 (旗 1 でも群化の対の問いは Gemma 3 のまま) ----------


class _Cfg:
    ollama_base_url = "http://localhost:11434"


@pytest.fixture
def sent_prompts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Ollama への raw の prompt を記録する (モデルは BUILTIN = 接頭辞つき SFT の raw 経路)。"""
    monkeypatch.setenv("MODEL_TIERS_CONFIG_DB", "0")
    invalidate_model_tiers_cache()
    got: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.path == "/api/generate" and body["raw"] is True
        got.append(body["prompt"])
        top = [{"token": "Yes", "logprob": -0.1}, {"token": "No", "logprob": -2.0}]
        return httpx.Response(
            200,
            json={
                "model": "m",
                "created_at": "2026-11-28T00:00:00Z",
                "response": "Yes",
                "done": True,
                "logprobs": [{"token": "Yes", "logprob": -0.1, "top_logprobs": top}],
            },
        )

    real = ollama.AsyncClient

    def factory(*_a: Any, **_k: Any) -> ollama.AsyncClient:
        return real(host="http://localhost:11434", transport=httpx.MockTransport(handler))

    monkeypatch.setattr(ollama, "AsyncClient", factory)
    return got


def test_allowlist_is_the_recalibrated_production_steps() -> None:
    assert {
        Step.GEO_RESCUE_JUDGE.value,
        Step.THIN_BODY_JUDGE.value,
        Step.ORG_IDENTITY_JUDGE.value,
        Step.PIR_FOCUS_CLAIM_JUDGE.value,
        Step.SUBJECT_HARM_JUDGE.value,
        Step.CLAIM_SUPPORT_JUDGE.value,
    } == GEMMA4_FORMAT_STEPS


@pytest.mark.usefixtures("flag_on")
@pytest.mark.parametrize(
    "step",
    [Step.PAIR_JUDGE, Step.SEVERITY_AXES, Step.ASSIGN_EVIDENCE_JUDGE],
)
def test_flag_on_keeps_gemma3_for_other_steps(step: Step) -> None:
    assert probe_format_for(step) == PROBE_FORMAT_GEMMA3


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize(
    "step",
    [
        Step.GEO_RESCUE_JUDGE,
        Step.THIN_BODY_JUDGE,
        Step.ORG_IDENTITY_JUDGE,
        Step.PIR_FOCUS_CLAIM_JUDGE,
        Step.PAIR_JUDGE,
        Step.SEVERITY_AXES,
    ],
)
async def test_probe_choice_prompt_format_per_step(
    step: Step, on: bool, sent_prompts: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    if on:
        monkeypatch.setenv(GEMMA4_FORMAT_ENV, "1")
    else:
        monkeypatch.setenv(GEMMA4_FORMAT_ENV, "0")
    got = await dp.probe_choice(step, "質問", ("Yes", "No"), config=_Cfg())  # type: ignore[arg-type]
    assert got is not None
    gemma4 = on and step.value in GEMMA4_FORMAT_STEPS
    assert sent_prompts[-1].startswith("<bos><|turn>user\n" if gemma4 else "<start_of_turn>user\n")


async def _pair_and_dedup_prompts(sent: list[str]) -> list[str]:
    from src.eventnews import pair_probe
    from src.pipeline import dedup_pair_probe

    sent.clear()
    a = ("見出しA", "要約A。", "媒体A")
    b = ("見出しB", "要約B。", "媒体B")
    await pair_probe.probe_pair(a, b, config=_Cfg())  # type: ignore[arg-type]

    class _Repo:
        pass

    def _root(_repo: Any, _aid: str) -> tuple[str, str]:
        return ("根の見出し", "根の要約。")

    import unittest.mock as um

    with um.patch.object(dedup_pair_probe, "_root_text", _root):
        await dedup_pair_probe.p_same(
            _Repo(),
            title="t",
            summary="s",
            prior_article_id="x",
            config=_Cfg(),  # type: ignore[arg-type]
        )
    return list(sent)


async def test_pair_and_dedup_prompts_unchanged_with_flag_on(
    sent_prompts: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(GEMMA4_FORMAT_ENV, raising=False)
    off = await _pair_and_dedup_prompts(sent_prompts)
    monkeypatch.setenv(GEMMA4_FORMAT_ENV, "1")
    on = await _pair_and_dedup_prompts(sent_prompts)
    assert len(off) == 3 and off == on
    assert all(p.startswith("<start_of_turn>user\n") for p in on)


@pytest.mark.usefixtures("flag_on")
def test_assign_threshold_stays_on_gemma3_entry() -> None:
    # assign は Gemma 4 の対象外: 旗 1 でも従来の項 (s26r) を読む
    got = pt.effective_threshold(Step.ASSIGN_EVIDENCE_JUDGE, fallback=0.5, model=S26R)
    assert got == pytest.approx(0.9241418220680101)


# ---------- 形式の明示 (群化の対の問い v3、2026-11-28) ----------


@pytest.mark.parametrize("on", [False, True])
async def test_explicit_gemma4_format_ignores_flag_and_step(
    on: bool, sent_prompts: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    if on:
        monkeypatch.setenv(GEMMA4_FORMAT_ENV, "1")
    else:
        monkeypatch.setenv(GEMMA4_FORMAT_ENV, "0")
    got = await dp.probe_choice(
        Step.PAIR_JUDGE,
        "質問",
        ("Yes", "No"),
        config=_Cfg(),  # type: ignore[arg-type]
        probe_format=PROBE_FORMAT_GEMMA4,
    )
    assert got is not None
    assert sent_prompts[-1].startswith("<bos><|turn>user\n")


@pytest.mark.usefixtures("flag_off")
async def test_omitted_format_is_unchanged(sent_prompts: list[str]) -> None:
    await dp.probe_choice(Step.PAIR_JUDGE, "質問", ("Yes", "No"), config=_Cfg())  # type: ignore[arg-type]
    first = sent_prompts[-1]
    await dp.probe_choice(
        Step.PAIR_JUDGE,
        "質問",
        ("Yes", "No"),
        config=_Cfg(),  # type: ignore[arg-type]
        probe_format=None,
    )
    assert sent_prompts[-1] == first and first.startswith("<start_of_turn>user\n")


async def test_unknown_format_is_rejected() -> None:
    with pytest.raises(ValueError, match="形式"):
        await dp.probe_choice(
            Step.PAIR_JUDGE,
            "質問",
            ("Yes", "No"),
            config=_Cfg(),  # type: ignore[arg-type]
            probe_format="gemma5",
        )
