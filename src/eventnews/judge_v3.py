# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の対の判定 v3 — 対の問い v3 (Gemma 4) の確率 + 特徴の RF (2026-11-28)。

v2 (``judge_v2``) と同じ特徴 (``pair_features`` + ``judge_v2.EXTRA_NAMES``) に、問いの確率の列を v3 に替えたもの。
学習は ``scripts/train_pair_judge_v3.py`` (正解の 884 組・事象で分けた交差検証)。
τ (承認のしきい値) は学習時の out-of-fold の予測で、誤統合 2 : 取りこぼし 1 の代償 (2026-11-28 利用者判断) の
期待損失が最小の点。docs/replay_prereg/pair_question_v3.md。

⚠ 特徴量の作り方は学習と本番で同じ関数 (``feature_vector_v3``)。列の名前は ``load_model`` が照合する。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from src.eventnews import pair_shadow
from src.eventnews.judge_v2 import DEF_CHOICES, EXTRA_NAMES, NEUTRAL, ArticleSide, _extra
from src.eventnews.pair_features import FEATURE_NAMES, pair_features
from src.eventnews.pair_probe_v3 import PROBE_FORMAT_V3, QUESTION_VERSION_V3
from src.logging_config import get_logger
from src.tools.tree_forest import forest_probability

_log = get_logger(__name__)

DEFAULT_MODEL_PATH = Path("config/models/pair_judge_v3.json")
#: 問いは v3 の 1 問だけ (事前登録 pair_question_v3 §4: 今の問いを足した R1 と比べて 3 つの対の AUC がどれも − 0.005 以内)
PROBE_NAMES_V3: tuple[str, ...] = tuple(f"p_v3_{c}" for c in DEF_CHOICES)
#: P2-03: pair_features のうち event_kind 由来 4 列 (kind_*) を除いた 19 列 (S 疎結合化)
_NON_KIND_PAIR_INDICES: tuple[int, ...] = tuple(
    i for i, n in enumerate(FEATURE_NAMES) if not n.startswith("kind_")
)
_BASE_V3_NAMES: tuple[str, ...] = tuple(FEATURE_NAMES[i] for i in _NON_KIND_PAIR_INDICES)
FEATURE_NAMES_V3: tuple[str, ...] = _BASE_V3_NAMES + EXTRA_NAMES + PROBE_NAMES_V3


@dataclass(frozen=True)
class ProbeV3:
    """v3 の 4 択の確率 (Gemma 4 の書式)。"""

    p_def: Mapping[str, float] | None


def _probe_cols(probe: ProbeV3 | None) -> list[float]:
    p_def = (probe.p_def if probe else None) or {}
    return [float(p_def.get(c, NEUTRAL)) for c in DEF_CHOICES]


def feature_vector_v3(a: ArticleSide, b: ArticleSide, probe: ProbeV3 | None) -> list[float]:
    """``FEATURE_NAMES_V3`` の順。学習と本番で共有する。"""
    left = pair_shadow.build_side(a.member, a.vector, a.summary_vector, a.kind or "other")
    right = pair_shadow.build_side(b.member, b.vector, b.summary_vector, b.kind or "other")
    pf = pair_features(left, right)
    return [pf[i] for i in _NON_KIND_PAIR_INDICES] + _extra(a, b) + _probe_cols(probe)


@dataclass(frozen=True)
class JudgeV3Model:
    feature_names: tuple[str, ...]
    tau: float
    question_version: str
    probe_format: str
    probe_model: str
    _trees: tuple[dict[str, list[float]], ...]

    def probability(self, features: list[float]) -> float:
        if len(features) != len(self.feature_names):
            raise ValueError(
                f"特徴量の数が合いません: {len(features)} != {len(self.feature_names)}"
            )
        return forest_probability(self._trees, features)


@lru_cache(maxsize=4)
def load_model(path: str = str(DEFAULT_MODEL_PATH)) -> JudgeV3Model | None:
    """無い・壊れている・列名や問いの版・形式がコードと食い違うときは None (影の記録をしない)。"""
    p = Path(path)
    if not p.exists():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        names = tuple(raw["feature_names"])
        version = str(raw.get("question_version", ""))
        fmt = str(raw.get("probe_format", ""))
        if names != FEATURE_NAMES_V3 or version != QUESTION_VERSION_V3 or fmt != PROBE_FORMAT_V3:
            _log.warning(
                "pair_judge_v3_model_mismatch",
                names_match=names == FEATURE_NAMES_V3,
                version=version,
                probe_format=fmt,
            )
            return None
        return JudgeV3Model(
            feature_names=names,
            tau=float(raw["tau"]),
            question_version=version,
            probe_format=fmt,
            probe_model=str(raw.get("probe_model", "")),
            _trees=tuple(raw["trees"]),
        )
    except (OSError, ValueError, KeyError, TypeError) as e:
        _log.warning("pair_judge_v3_model_unreadable", error_type=type(e).__name__)
        return None
