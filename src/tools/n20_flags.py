"""n20 の本番の構造変更 (契約 T5) の旗。すべて既定 off = いまの出力と同一。

契約: data/eval/n20_contract_2026_11_02.md §3 T5・§4 U-A/U-B。
設計: data/eval/n20_s26_design_2026_10_29.md §2.2。

- ``FACT_ANCHOR`` (事象ニュース): off = eventnews-v6 / shadow = v6 で配信し、v7 (anchor つき) を
  別に生成して関門の件数だけ log / on = v7 + anchor の関門
- ``SLOT_RENDER`` (状況総括の render): off = render.j2 / shadow = 旧で配信し、v9 (節の部品) を別に
  生成して log / on = v9 + 確度語・反証・対立仮説をコードが描く (U-B)
- ``SPOTLIGHT_STAGED`` (Spotlight): off = 1 段の生成 / shadow = 1 段で配信し、多段を別に生成して
  所要と件数を log / on = 多段 (観点 a・b を LLM、(c) は対応表、(d) なし — U-A)
- ``DEEP_DIVE_SLOT_RENDER`` (深掘りの本文): off = 節の散文 / shadow = 散文で配信し、要点の形を別に
  生成して log / on = 要点の構造 → 文はコードが組む

- ``EVENTNEWS_ENTITY_GATE`` (事象ニュースの帰属の関門、FACT_ANCHOR が on / shadow のときだけ効く):
  off = 従来 / shadow = 違反の件数だけ log (``eventnews_entity_gate_shadow``、出力は不変) /
  on = ``entity_unsupported`` / ``entity_far_from_anchor`` の行も落とす
  (コードの既定 0、compose は shadow)
- ``EVENTNEWS_SUBJECT_SCHEMA`` (事象ニュースの eventnews-v8 = 行ごとの ``subject`` 欄と主体の関門、
  docs/eventnews_attribution_gate.md §2): ``0`` / ``1`` だけ (shadow は無い)。**FACT_ANCHOR が
  on のときだけ効く**。on = refine_v8.j2 + ``subject`` 欄の構造化出力 + ``subject_gate`` の違反の
  行を落とす。
  ⚠ 本番の n20rd は v8 を学習していない (n21 用)。コード・compose とも既定 0

値は ``0`` / ``off`` (既定)・``shadow``・``1`` / ``on``。**未知の値は off** (本番の挙動に倒す)。
shadow は LLM の呼び出しが増える (配信は変わらない)。旗を on にする切替は SW-N20 の側で行う。
"""

from __future__ import annotations

import os
from typing import Literal

FlagMode = Literal["off", "shadow", "on"]

FACT_ANCHOR_ENV = "FACT_ANCHOR"
SLOT_RENDER_ENV = "SLOT_RENDER"
SPOTLIGHT_STAGED_ENV = "SPOTLIGHT_STAGED"
DEEP_DIVE_SLOT_RENDER_ENV = "DEEP_DIVE_SLOT_RENDER"
EVENTNEWS_ENTITY_GATE_ENV = "EVENTNEWS_ENTITY_GATE"
EVENTNEWS_SUBJECT_SCHEMA_ENV = "EVENTNEWS_SUBJECT_SCHEMA"
#: eventnews-v9-slim (discrepancies を本体から外し、2+ 記事専用の discrepancy_check へ分離)。
#: FACT_ANCHOR=on かつ EVENTNEWS_SUBJECT_SCHEMA=1 のときだけ効く。既定 0 = v8 維持。
EVENTNEWS_SPLIT_DISCREPANCY_ENV = "EVENTNEWS_SPLIT_DISCREPANCY"
#: 深掘りの要点ごとの裏付け関門 (DEEP_DIVE_SLOT_RENDER=on のときだけ効く)。既定 on (= 1)
DEEP_DIVE_POINT_GROUNDING_ENV = "DEEP_DIVE_POINT_GROUNDING"
#: 多段 Spotlight の全体の上限 (秒)。未設定なら本番の step の上限 (STEP_REGISTRY の
#: PIR_SPOTLIGHT = 600 秒) と同じ。⚠ 未決: 設計 D は 3,000 秒、本番は 600 秒 (契約 §5-10)。
#: shadow の実測 (log ``spotlight_staged_shadow`` の elapsed_s) を見て決める。
SPOTLIGHT_STAGED_TIMEOUT_ENV = "SPOTLIGHT_STAGED_TIMEOUT_SECONDS"

#: 状況総括の slot render の読みやすさ補助 (slot_render_extras)
SLOT_RENDER_DEDUP_ENV = "SLOT_RENDER_DEDUP"

#: 状況総括を「横断のパターン」で描く (docs/synthesis_pattern_redesign.md)。off = 現行 /
#: shadow = 現行で配信しパターン版を別に作って件数だけ log・generation_inputs / on = パターン版
SYNTHESIS_PATTERNS_ENV = "SYNTHESIS_PATTERNS"

_ON = frozenset({"1", "on", "true"})
_SHADOW = frozenset({"shadow"})


def _mode(env: str, default: str = "0") -> FlagMode:
    raw = os.environ.get(env, default).strip().lower()
    if raw in _ON:
        return "on"
    if raw in _SHADOW:
        return "shadow"
    return "off"


def fact_anchor_mode() -> FlagMode:
    return _mode(FACT_ANCHOR_ENV)


def eventnews_entity_gate_mode() -> FlagMode:
    return _mode(EVENTNEWS_ENTITY_GATE_ENV)


def eventnews_subject_schema_on() -> bool:
    """eventnews-v8 (subject 欄) を使うか。``EVENTNEWS_SUBJECT_SCHEMA`` と FACT_ANCHOR がともに on。

    shadow の値は off と同じ (この旗に shadow は無い)。FACT_ANCHOR が off / shadow なら常に False。
    """
    return _mode(EVENTNEWS_SUBJECT_SCHEMA_ENV) == "on" and fact_anchor_mode() == "on"


def eventnews_split_discrepancy_on() -> bool:
    """eventnews-v9-slim (本体スリム化 + discrepancy_check 分離) を使うか。

    ``EVENTNEWS_SPLIT_DISCREPANCY`` / ``EVENTNEWS_SUBJECT_SCHEMA`` / ``FACT_ANCHOR`` が
    すべて on のときだけ True (shadow なし、既定 False)。
    """
    return _mode(EVENTNEWS_SPLIT_DISCREPANCY_ENV) == "on" and eventnews_subject_schema_on()


def slot_render_mode() -> FlagMode:
    return _mode(SLOT_RENDER_ENV)


def synthesis_patterns_mode() -> FlagMode:
    return _mode(SYNTHESIS_PATTERNS_ENV)


def slot_render_dedup_on() -> bool:
    return _mode(SLOT_RENDER_DEDUP_ENV) == "on"


def spotlight_staged_mode() -> FlagMode:
    return _mode(SPOTLIGHT_STAGED_ENV)


def deep_dive_slot_render_mode() -> FlagMode:
    return _mode(DEEP_DIVE_SLOT_RENDER_ENV)


def deep_dive_point_grounding_mode() -> FlagMode:
    """未設定は on。未知の値は off (他の旗と同じ)。"""
    return _mode(DEEP_DIVE_POINT_GROUNDING_ENV, default="1")


#: 多段 Spotlight の全体の上限の既定 (秒)。設計 D:140・263 の 3,000 秒 (H5、11-05 利用者判断)。
#: 1 段の step の上限 (STEP_REGISTRY の 600 秒) とは別 — 多段は 3 段 + 関門の再生成を含む。
SPOTLIGHT_STAGED_TIMEOUT_DEFAULT_SECONDS = 3000.0


def spotlight_staged_timeout_seconds() -> float:
    """多段 Spotlight の全体の上限。未設定・不正・0 以下は既定の 3,000 秒。"""
    default = SPOTLIGHT_STAGED_TIMEOUT_DEFAULT_SECONDS
    raw = os.environ.get(SPOTLIGHT_STAGED_TIMEOUT_ENV, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        return default
    return value if value > 0 else default
