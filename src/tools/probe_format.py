# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""logprob 判定の raw の組み方 (probe の形式) の旗と名前 (2026-11-28)。

``decision_probe`` の raw は旗 ``DECISION_PROBE_GEMMA4_FORMAT`` で組み方が変わり、確率の目盛りも変わる
(docs/replay_prereg/probe_format_gemma4.md)。probe の確率で較正・学習した物 (しきい値の表・ML の JSON)
はこの形式の名前を持ち、本番の形式と食い違えば使わない。依存の無い小さな部品 (numpy だけの
推論部品からも読めるように、``decision_probe`` から分けた)。
"""

from __future__ import annotations

import os

#: raw の組み方を Gemma 4 の区切りにする旗 (既定 0 = 従来の Gemma 3 の区切り)。
GEMMA4_FORMAT_ENV = "DECISION_PROBE_GEMMA4_FORMAT"
#: 旗 0 = Gemma 3 の区切り (11-28 までの全ての較正・学習はこの形)。
PROBE_FORMAT_GEMMA3 = "gemma3_turns"
#: 旗 1 = 学習 (train_lora.py の encode) と同じ BOS + Gemma 4 の区切り。
PROBE_FORMAT_GEMMA4 = "gemma4_turns_bos"
#: 形式ごとの表のキーの接尾辞 (Gemma 3 は接尾辞なし = 既存のキーのまま)。
FORMAT_KEY_SUFFIX: dict[str, str] = {PROBE_FORMAT_GEMMA3: "", PROBE_FORMAT_GEMMA4: "@gemma4"}


def gemma4_format_enabled() -> bool:
    """``DECISION_PROBE_GEMMA4_FORMAT`` が ``1`` か (呼ぶたびに読む)。"""
    return os.environ.get(GEMMA4_FORMAT_ENV, "0").strip() == "1"


def current_probe_format() -> str:
    """いまの raw の組み方の名前。"""
    return PROBE_FORMAT_GEMMA4 if gemma4_format_enabled() else PROBE_FORMAT_GEMMA3


def format_key(model: str, probe_format: str | None = None) -> str:
    """モデル名 + 形式の表のキー。Gemma 3 はモデル名そのもの (既存の表と同じ)。"""
    fmt = current_probe_format() if probe_format is None else probe_format
    return model.strip() + FORMAT_KEY_SUFFIX[fmt]
