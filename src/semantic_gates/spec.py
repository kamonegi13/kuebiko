# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""意味の関門の宣言 (``GateSpec``) と判定 (``GateDecision``) — 依存の小さい純粋な部品 (2026-11-28)。

手作りの辞書 (語・正規表現の一覧) の判断を、logprob の問い 1 つで置き換えるための共通の形。
1 関門 = 問い 1 つ (step・文面・入力・選択肢・較正する選択肢・LLM が使えないときの倒し方・旗)。
設計は docs/dictionary_replacement_design.md §3。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from src.tools import env as runtime_env
from src.tools.model_tiers import Step

Mode = Literal["0", "shadow", "1"]
Unavailable = Literal["fail_open", "fail_closed"]
#: しきい値表 (probe_thresholds.json) で、較正する選択肢の確率のしきい値を引く問い名
THRESHOLD_QUESTION = "main"
#: 問いの版 (文面 + 選択肢の sha256 の先頭)。記録の鍵に入り、文面を変えると古い記録を使わない
_VERSION_CHARS = 12


def gate_mode(env: str) -> Mode:
    """旗 ``env`` の値 (``0`` / ``shadow`` / ``1``)。未知・未設定は ``0``。

    ⚠ この段では ``1`` (本番の判定に使う) の経路は未実装。呼び手は ``1`` を shadow と同じに扱う。
    """
    raw = runtime_env.flag(env, "shadow").strip().lower()
    if raw == "shadow":
        return "shadow"
    return "1" if raw == "1" else "0"


@dataclass(frozen=True)
class GateSpec:
    """意味の関門 1 つの宣言。"""

    name: str
    step: Step
    #: 問いの文面。``{欄名}`` に ``input_fields`` の値を入れる (値の中の波括弧は解釈しない)
    template: str
    input_fields: tuple[str, ...]
    #: 選択肢 (先頭のトークンが互いに違う語)
    choices: tuple[str, ...]
    #: しきい値を較正する選択肢 (この確率 ≥ しきい値ならこのラベル)
    positive: str
    mode_env: str
    on_unavailable: Unavailable
    #: on_unavailable を選んだ理由 (登録簿の読み手のため)
    unavailable_reason: str

    def question(self, inputs: Mapping[str, str]) -> str:
        """入力 → 問いの文面。欄が欠けていれば ``KeyError``。"""
        return self.template.format_map({f: str(inputs[f]) for f in self.input_fields})

    @property
    def question_version(self) -> str:
        """文面 + 選択肢の版。"""
        blob = json.dumps([self.template, list(self.choices)], ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:_VERSION_CHARS]

    def mode(self) -> Mode:
        return gate_mode(self.mode_env)


def input_sha(spec: GateSpec, inputs: Mapping[str, str]) -> str:
    """問いに渡す入力の sha256 (入力が変われば記録を使い回さない)。"""
    blob = json.dumps([str(inputs.get(f, "")) for f in spec.input_fields], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class GateDecision:
    """1 対象の判定。``calibrated`` が偽ならしきい値の項が無く argmax で決めた値。"""

    gate: str
    subject_id: str
    label: str
    probs: Mapping[str, float]
    calibrated: bool
    model: str
    probe_format: str
    question_version: str
    baseline: str | None = None
    cached: bool = False


def label_for(
    spec: GateSpec, probs: Mapping[str, float], threshold: float | None
) -> tuple[str, bool]:
    """確率 → (ラベル, 較正済みか)。しきい値が無ければ argmax (未較正)。

    しきい値があれば ``positive`` の確率 ≥ しきい値で ``positive``、そうでなければ残りの選択肢の argmax。
    """
    if threshold is None:
        return max(spec.choices, key=lambda c: probs.get(c, 0.0)), False
    if probs.get(spec.positive, 0.0) >= threshold:
        return spec.positive, True
    rest = [c for c in spec.choices if c != spec.positive]
    return max(rest, key=lambda c: probs.get(c, 0.0)), True


__all__ = [
    "THRESHOLD_QUESTION",
    "GateDecision",
    "GateSpec",
    "Mode",
    "gate_mode",
    "input_sha",
    "label_for",
]
