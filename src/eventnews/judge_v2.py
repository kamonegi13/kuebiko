# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の対の判定 v2 — 定義 v2 の問いの確率 (Jev 型) と特徴量のランダムフォレスト (2026-11-27)。

docs/eventnews_grouping_plan_v2.md §13〜15。新しい標本 199 組の最終判定 (V1) で、承認の適合率 0.99・
同じ事象の回収率 0.48 (今の ``pair_model``: 0.54・0.14)。今の判定役は対の段階で承認の約半分が誤り
(系統・包含・別) で、後段の関門が止めていた。

⭐ 特徴量の作り方は**学習と本番で同じ関数** (``feature_vector``) を使う。列がずれるとモデルは黙って
別の列を読む (``pair_model`` の 09-03 と同じ型の無音故障) — ``load_model`` が名前を照合する。
段落の対応 (``cover_min`` / ``cover_max``) は本番で段落の埋め込みを持つまで外した版 (学習の交差検証で
適合 0.95 の点の回収 0.676 → 0.634)。

本番の判断は変えない。旗 ``PAIR_JUDGE_V2`` = ``0`` (既定) / ``shadow`` (新旧の判定を記録するだけ)。
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from src.eventnews import pair_shadow
from src.eventnews.leak_listing import is_leak_listing_pair
from src.eventnews.models import FREQ_CAP_EXEMPT_TYPES, MemberArticle
from src.eventnews.pair_features import FEATURE_NAMES, pair_features
from src.logging_config import get_logger
from src.tools.tree_forest import forest_probability

_log = get_logger(__name__)

MODE_ENV = "PAIR_JUDGE_V2"
DEFAULT_MODEL_PATH = Path("config/models/pair_judge_v2.json")
#: 問いの確率が無いときの値 (学習時の欠けの扱いと同じ)
NEUTRAL = 0.5
#: 定義 v2 の問いの選択肢 (``pair_probe`` と同じ並び)
DEF_CHOICES: tuple[str, ...] = ("同一", "系統", "包含", "別")
EXTRA_NAMES: tuple[str, ...] = (
    "cos",
    "gap_h",
    "n_shared_capped",
    "n_shared_uncapped",
    "n_freq_only",
    "no_shared",
    "digest_any",
    "leak_listing",
)
PROBE_NAMES: tuple[str, ...] = tuple(f"p_def_{c}" for c in DEF_CHOICES) + ("p_cur",)
FEATURE_NAMES_V2: tuple[str, ...] = tuple(FEATURE_NAMES) + EXTRA_NAMES + PROBE_NAMES


def mode() -> str:
    """``0`` (既定) / ``shadow``。読めない値は 0。"""
    raw = os.environ.get(MODE_ENV, "0").strip().lower()
    return "shadow" if raw == "shadow" else "0"


@dataclass(frozen=True)
class PairProbe:
    """対の問いの確率。``p_def`` は定義 v2 の 4 択、``p_cur`` は今の問いの「はい」。"""

    p_def: Mapping[str, float] | None
    p_cur: float | None


@dataclass(frozen=True)
class ArticleSide:
    """1 記事ぶんの入力 (統合の入力 ``MergeInputs`` から作る)。"""

    member: MemberArticle
    vector: np.ndarray
    summary_vector: np.ndarray | None
    kind: str
    capped: frozenset[tuple[str, str]]
    uncapped: frozenset[tuple[str, str]]
    #: 掲載の形の判定に渡す題 (和訳の題 + 改行 + 原題)
    gate_title: str
    is_digest: bool


def _extra(a: ArticleSide, b: ArticleSide) -> list[float]:
    shared_c = a.capped & b.capped
    shared_u = {k for k in a.uncapped & b.uncapped if k[0] != "pir"}
    freq_only = {k for k in shared_u if k not in shared_c and k[0] not in FREQ_CAP_EXEMPT_TYPES}
    leak = is_leak_listing_pair(
        freq_only, (a.member.article_id, a.gate_title), (b.member.article_id, b.gate_title)
    )
    gap_h = abs((a.member.anchor_ts - b.member.anchor_ts).total_seconds()) / 3600
    return [
        float(np.dot(a.vector, b.vector)),
        gap_h,
        float(len(shared_c)),
        float(len(shared_u)),
        float(len(freq_only)),
        float(not shared_u),
        float(a.is_digest or b.is_digest),
        float(leak),
    ]


def _probe(probe: PairProbe | None) -> list[float]:
    p_def = (probe.p_def if probe else None) or {}
    p_cur = probe.p_cur if probe and probe.p_cur is not None else NEUTRAL
    return [float(p_def.get(c, NEUTRAL)) for c in DEF_CHOICES] + [float(p_cur)]


def feature_vector(a: ArticleSide, b: ArticleSide, probe: PairProbe | None) -> list[float]:
    """``FEATURE_NAMES_V2`` の順の特徴量。学習 (``scripts/train_pair_judge_v2.py``) と本番で共有する。"""
    left = pair_shadow.build_side(a.member, a.vector, a.summary_vector, a.kind or "other")
    right = pair_shadow.build_side(b.member, b.vector, b.summary_vector, b.kind or "other")
    return list(pair_features(left, right)) + _extra(a, b) + _probe(probe)


@dataclass(frozen=True)
class JudgeV2Model:
    feature_names: tuple[str, ...]
    threshold: float
    question_version: str
    probe_model: str
    _trees: tuple[dict[str, list[float]], ...]

    def probability(self, features: list[float]) -> float:
        if len(features) != len(self.feature_names):
            raise ValueError(
                f"特徴量の数が合いません: {len(features)} != {len(self.feature_names)}"
            )
        return forest_probability(self._trees, features)

    def approves(self, features: list[float]) -> bool:
        return self.probability(features) >= self.threshold


@lru_cache(maxsize=4)
def load_model(path: str = str(DEFAULT_MODEL_PATH)) -> JudgeV2Model | None:
    """モデルの JSON を読む。無い・壊れている・特徴量の名前がコードと食い違うときは None (記録しない)。"""
    p = Path(path)
    if not p.exists():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        names = tuple(raw["feature_names"])
        if names != FEATURE_NAMES_V2:
            _log.warning(
                "pair_judge_v2_feature_mismatch", model=len(names), code=len(FEATURE_NAMES_V2)
            )
            return None
        return JudgeV2Model(
            feature_names=names,
            threshold=float(raw["threshold"]),
            question_version=str(raw.get("question_version", "")),
            probe_model=str(raw.get("probe_model", "")),
            _trees=tuple(raw["trees"]),
        )
    except (OSError, ValueError, KeyError, TypeError) as e:
        _log.warning("pair_judge_v2_model_unreadable", error_type=type(e).__name__)
        return None
