# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""深刻さ C (9 問の logprob + RF) の shadow: 特徴量・モデル・外す記事・記録・集計・API・flag。

配信・重要度は変えない (記録のみ) ことと、問いを当てない記事に GPU を使わないことを固定する。
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest

from src.cti import severity_c as sc
from src.eval.severity_gold_marks import ROUNDUP_GOLD_S3_IDS, gold_exclusion
from src.tools.tree_forest import forest_probability

_META = sc.ArticleMeta("breach", "breaking", "breach", True, 9.8, 1_000_000.0, 3)
_PROBE_MODEL = "kuebiko-sft:s23i"


def _tree(feature: int, threshold: float, low: float, high: float) -> dict[str, list[float]]:
    return {
        "left": [1, -1, -1],
        "right": [2, -1, -1],
        "feature": [feature, -2, -2],
        "threshold": [threshold, 0.0, 0.0],
        "proba": [0.5, low, high],
    }


def _write_model(
    path: Path, *, names: list[str] | None = None, probe_model: str = _PROBE_MODEL
) -> None:
    names = names or ["p.severe", "cat=breach", "kev"]
    raw = {
        "version": 1,
        "model_version": "severity_s3.test",
        "probe_model": probe_model,
        "feature_names": names,
        "threshold": 0.5,
        "trees": [_tree(0, 0.0, 0.1, 0.9)],  # logit(P(severe)) > 0 → 0.9
    }
    path.write_text(json.dumps(raw), encoding="utf-8")


def _model(tmp_path: Path) -> sc.SeverityCModel:
    path = tmp_path / "m.json"
    _write_model(path)
    loaded = sc.load_severity_c_model(str(path))
    assert loaded is not None
    return loaded


class TestQuestions:
    def test_nine_fixed_questions_in_order(self) -> None:
        assert sc.QUESTION_IDS == (
            "cyber", "new_event", "harm_confirmed", "exploited", "wide",
            "critical", "state", "large", "severe",
        )  # fmt: skip
        # 言い回しは比較で固定した (直すと RF の学習時の特徴とずれる)。変えるなら学習し直して指紋も更新する
        digest = hashlib.sha256(json.dumps(sc.QUESTIONS, ensure_ascii=False).encode()).hexdigest()
        assert digest[:16] == "b26b527c5a8f7b33"

    def test_prompt_puts_body_before_question(self) -> None:
        text = sc.build_question("見出し", "2026-10-01", "本文" * 10, "問い?")

        assert text.index("本文") < text.index("# 問い")
        assert "公開日: 2026-10-01" in text

    def test_body_is_truncated_and_missing_date_is_unknown(self) -> None:
        text = sc.build_question("t", None, "x" * (sc.BODY_MAX_CHARS + 500), "q")

        assert "公開日: 不明" in text
        assert text.count("x") == sc.BODY_MAX_CHARS


class TestFeatureVector:
    def test_probe_logit_onehot_and_numeric(self) -> None:
        names = ["p.severe", "p.cyber", "cat=breach", "cat=apt", "type=breaking", "kind=roundup",
                 "kev", "cvss", "cvss_ge9", "log_loss", "n_cves"]  # fmt: skip

        got = sc.feature_vector(names, {"severe": 0.5, "cyber": None}, _META)

        assert got[0] == pytest.approx(0.0)  # logit(0.5)
        assert got[1] == 0.0  # 欠測は中立
        assert got[2:6] == [1.0, 0.0, 1.0, 0.0]
        assert got[6] == 1.0
        assert got[7] == pytest.approx(0.98)
        assert got[8] == 1.0
        assert got[9] == pytest.approx(math.log1p(1_000_000.0) / 25.0)
        assert got[10] == pytest.approx(3 / 20)

    def test_probability_is_clamped_in_logit(self) -> None:
        (hi,) = sc.feature_vector(["p.severe"], {"severe": 1.0}, _META)
        (lo,) = sc.feature_vector(["p.severe"], {"severe": 0.0}, _META)

        assert hi == pytest.approx(-lo)
        assert hi < 10

    def test_unknown_feature_name_raises(self) -> None:
        with pytest.raises(ValueError, match="未知の特徴量"):
            sc.feature_vector(["bogus"], {}, _META)


class TestModelLoad:
    def test_loads_and_scores(self, tmp_path: Path) -> None:
        model = _model(tmp_path)

        high = model.probability({"severe": 0.99}, _META)
        low = model.probability({"severe": 0.01}, _META)

        assert high == pytest.approx(0.9)
        assert low == pytest.approx(0.1)
        assert model.probe_model == _PROBE_MODEL
        assert model.threshold == 0.5

    def test_missing_or_broken_model_is_none(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        unknown = tmp_path / "unk.json"
        _write_model(unknown, names=["p.severe", "weird"])

        assert sc.load_severity_c_model(str(tmp_path / "none.json")) is None
        assert sc.load_severity_c_model(str(bad)) is None
        assert sc.load_severity_c_model(str(unknown)) is None


class TestForestProbability:
    def test_threshold_is_compared_in_float64(self) -> None:
        # Arrange: float32 では 1.875 と区別できない閾値 (1.8749999) に特徴量 1.875 が来る。
        # 閾値を float32 に丸めると「以下」と誤判定して左に進む
        tree: dict[str, list[float]] = {
            "left": [1, -1, -1], "right": [2, -1, -1], "feature": [0, -2, -2],
            "threshold": [1.8749999, 0.0, 0.0], "proba": [0.5, 0.0, 1.0],
        }  # fmt: skip

        # Act / Assert
        assert forest_probability([tree], [1.875]) == 1.0
        assert forest_probability([tree], [1.8749999]) == 0.0

    def test_averages_trees(self) -> None:
        leaf0: dict[str, list[float]] = {
            "left": [-1],
            "right": [-1],
            "feature": [-2],
            "threshold": [0.0],
            "proba": [0.2],
        }
        leaf1 = {**leaf0, "proba": [0.6]}

        assert forest_probability([leaf0, leaf1], [0.0]) == pytest.approx(0.4)


class TestScope:
    @pytest.mark.parametrize(
        ("basis", "kind", "expected"),
        [
            ("non_cyber", "", "non_cyber"),
            ("derivative", "", "derivative"),
            ("incident", "roundup", "roundup"),
            ("incident", "breach", None),
            ("no_axes", "", None),
            ("kev", "advisory", None),
        ],
    )
    def test_skip_reason(self, basis: str, kind: str, expected: str | None) -> None:
        assert sc.scope_skip_reason(basis, kind) == expected


class TestGoldMarks:
    def test_roundup_kind_and_listed_ids_are_excluded(self) -> None:
        assert gold_exclusion("x", "roundup") == "roundup"
        for aid in ROUNDUP_GOLD_S3_IDS:
            assert gold_exclusion(aid, "advisory") == "roundup"
        assert len(ROUNDUP_GOLD_S3_IDS) == 4

    def test_ordinary_article_is_kept(self) -> None:
        assert gold_exclusion("rss:https://example.com/a", "breach") is None


def test_fill_rate_metric_retired() -> None:
    from src.ui.services.fill_rate_audit import METRICS

    assert "severity_c_shadow" not in {m.key for m in METRICS}
