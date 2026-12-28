"""n20 系の残存フラグ (事象ニュース帰属・分割関門 + 多段 Spotlight タイムアウト)。

- ``EVENTNEWS_ENTITY_GATE`` (事象ニュースの帰属の関門):
  off = 従来 / shadow = 違反の件数だけ log (``eventnews_entity_gate_shadow``、出力は不変) /
  on = ``entity_unsupported`` / ``entity_far_from_anchor`` の行も落とす
  (コードの既定 0、compose は shadow)
- ``EVENTNEWS_SUBJECT_SCHEMA`` (事象ニュースの eventnews-v8 = 行ごとの ``subject`` 欄と主体の関門、
  docs/eventnews_attribution_gate.md §2): ``0`` / ``1`` だけ (shadow は無い)。
  on = refine_v8.j2 + ``subject`` 欄の構造化出力 + ``subject_gate`` の違反の行を落とす。
  ⚠ 本番の n20rd は v8 を学習していない (n21 用)。コード・compose とも既定 0

値は ``0`` / ``off`` (既定)・``shadow``・``1`` / ``on``。**未知の値は off** (本番の挙動に倒す)。
"""

from __future__ import annotations

from typing import Literal

from src.tools import env

FlagMode = Literal["off", "shadow", "on"]

EVENTNEWS_ENTITY_GATE_ENV = "EVENTNEWS_ENTITY_GATE"
EVENTNEWS_SUBJECT_SCHEMA_ENV = "EVENTNEWS_SUBJECT_SCHEMA"
#: eventnews-v9-slim (discrepancies を本体から外し、2+ 記事専用の discrepancy_check へ分離)。
#: EVENTNEWS_SUBJECT_SCHEMA=1 のときだけ効く。既定 0 = v8 維持。
EVENTNEWS_SPLIT_DISCREPANCY_ENV = "EVENTNEWS_SPLIT_DISCREPANCY"
#: 相違欄の conflict の行 (媒体間の食い違い) を保存・公開するか。既定 0 = 関門で落とす。
#: ローカルの提案役・検証役が定義 (2 文を並べて明確な事実矛盾) の精度に届くまで出さない
#: (docs/design/discrepancy_check_redesign_1226.md §5.9)。1 = 従来どおり関門を通った行を残す。
EVENTNEWS_CONFLICT_ROWS_ENV = "EVENTNEWS_CONFLICT_ROWS"
#: 事象ニュースの unknowns 欄で、入力に日本の語が無いのに日本への影響を書いた定型行を
#: 機械の関門で落とすか (IN-02 / V01)。gate (既定) = 落とす / 0 = 全行を残す。
EVENTNEWS_UNKNOWNS_STATED_ENV = "EVENTNEWS_UNKNOWNS_STATED"
#: 事象ニュースの事実行に speaker 欄を足し、出典外の speaker を空にするか (IN-17 / V22)。
#: 0 (既定) = 欄なし / 1 = 欄あり (V22 合格まで既定 0)。
EVENTNEWS_SPEAKER_COLUMN_ENV = "EVENTNEWS_SPEAKER_COLUMN"
#: 多段 Spotlight の全体の上限 (秒)。未設定なら本番の step の上限 (STEP_REGISTRY の
#: PIR_SPOTLIGHT = 600 秒) と同じ。⚠ 未決: 設計 D は 3,000 秒、本番は 600 秒 (契約 §5-10)。
#: shadow の実測 (log ``spotlight_staged_shadow`` の elapsed_s) を見て決める。
SPOTLIGHT_STAGED_TIMEOUT_ENV = "SPOTLIGHT_STAGED_TIMEOUT_SECONDS"

_ON = frozenset({"1", "on", "true"})
_SHADOW = frozenset({"shadow"})


def _mode(env_name: str, default: str = "0") -> FlagMode:
    raw = env.flag(env_name, default).strip().lower()
    if raw in _ON:
        return "on"
    if raw in _SHADOW:
        return "shadow"
    return "off"


def eventnews_entity_gate_mode() -> FlagMode:
    return _mode(EVENTNEWS_ENTITY_GATE_ENV, "shadow")


def eventnews_subject_schema_on() -> bool:
    """eventnews-v8 (subject 欄) を使うか。shadow は off と同じ。"""
    return _mode(EVENTNEWS_SUBJECT_SCHEMA_ENV, "1") == "on"


def eventnews_split_discrepancy_on() -> bool:
    """eventnews-v9-slim (本体スリム化 + discrepancy_check 分離) を使うか。

    ``EVENTNEWS_SPLIT_DISCREPANCY`` と ``EVENTNEWS_SUBJECT_SCHEMA`` が on のときだけ True。
    """
    return _mode(EVENTNEWS_SPLIT_DISCREPANCY_ENV, "1") == "on" and eventnews_subject_schema_on()


def eventnews_conflict_rows_on() -> bool:
    """相違欄の conflict の行を残すか (既定は落とす。shadow は off と同じ)。"""
    return _mode(EVENTNEWS_CONFLICT_ROWS_ENV) == "on"


def eventnews_unknowns_stated_mode() -> Literal["off", "gate"]:
    """事象ニュース unknowns 関門モード (IN-02 / V01)。既定 ``gate`` で未記載日本行を落とす。"""
    raw = env.flag(EVENTNEWS_UNKNOWNS_STATED_ENV, "gate").strip().lower()
    return "gate" if raw == "gate" else "off"


def eventnews_speaker_column_on() -> bool:
    """事象ニュースの事実行に speaker 欄を含めるか (IN-17 / V22)。既定 False。"""
    return _mode(EVENTNEWS_SPEAKER_COLUMN_ENV, "0") == "on"


#: 多段 Spotlight の全体の上限の既定 (秒)。設計 D:140・263 の 3,000 秒 (H5、11-05 利用者判断)。
#: 1 段の step の上限 (STEP_REGISTRY の 600 秒) とは別 — 多段は 3 段 + 関門の再生成を含む。
SPOTLIGHT_STAGED_TIMEOUT_DEFAULT_SECONDS = 300.0


def spotlight_staged_timeout_seconds() -> float:
    """多段 Spotlight の全体の上限。未設定・不正・0 以下は既定の 3,000 秒。"""
    default = SPOTLIGHT_STAGED_TIMEOUT_DEFAULT_SECONDS
    raw = env.flag(SPOTLIGHT_STAGED_TIMEOUT_ENV).strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        return default
    return value if value > 0 else default
