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
#: 旗 1 で Gemma 4 の区切りにする step (``Step`` の値)。**較正し直した本番の判定だけ** (しきい値・学習版を
#: Gemma 4 の確率で作り直したもの)。ここに無い step は旗に関わらず Gemma 3 の区切りのまま —
#: 群化の対の問い (``pair_judge``: pair_judge_v2 の shadow・``dedup_pair_probe``) は判定待ちの記録が
#: 旧い目盛りで集まっているため s27 の切替まで動かさない (11-28 調整役の判断)。深刻さ C (``severity_axes``、
#: 停止中)・``assign_evidence_judge`` (無効) も同じ。
GEMMA4_FORMAT_STEPS: frozenset[str] = frozenset(
    {
        "geo_rescue_judge",
        "thin_body_judge",
        "org_identity_judge",
        "pir_focus_claim_judge",
        # 意味の関門 (11-28 新設。最初から Gemma 4 の確率で較正する)
        "article_scope_judge",
        "claim_direction_judge",
        # 主題の組織自身の被害 (12-11 新設、つなぎの関門。最初から Gemma 4 の確率で較正する)
        "subject_harm_judge",
    }
)
#: 形式ごとの表のキーの接尾辞 (Gemma 3 は接尾辞なし = 既存のキーのまま)。
FORMAT_KEY_SUFFIX: dict[str, str] = {PROBE_FORMAT_GEMMA3: "", PROBE_FORMAT_GEMMA4: "@gemma4"}


def gemma4_format_enabled() -> bool:
    """``DECISION_PROBE_GEMMA4_FORMAT`` が ``1`` か (呼ぶたびに読む)。"""
    return os.environ.get(GEMMA4_FORMAT_ENV, "0").strip() == "1"


def current_probe_format() -> str:
    """旗の段の形式の名前 (道具のファイル名用)。判定ごとの形式は ``probe_format_for``。"""
    return PROBE_FORMAT_GEMMA4 if gemma4_format_enabled() else PROBE_FORMAT_GEMMA3


def probe_format_for(step: str) -> str:
    """その step の判定が使う形式。旗 1 かつ ``GEMMA4_FORMAT_STEPS`` の step だけ Gemma 4。"""
    value = str(getattr(step, "value", step))
    if gemma4_format_enabled() and value in GEMMA4_FORMAT_STEPS:
        return PROBE_FORMAT_GEMMA4
    return PROBE_FORMAT_GEMMA3


def format_key(model: str, probe_format: str) -> str:
    """モデル名 + 形式の表のキー。Gemma 3 はモデル名そのもの (既存の表と同じ)。"""
    return model.strip() + FORMAT_KEY_SUFFIX[probe_format]
