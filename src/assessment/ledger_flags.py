"""台帳の旗。

値は ``0`` / ``off`` (既定 = 従来と同一)・``shadow`` (計算して log / 記録だけ、出力は不変)・
``1`` / ``on`` (適用)。**未知の値は off**。旗は呼び出しのたびに環境変数から読む。
"""

from __future__ import annotations

import os
from typing import Literal

FlagMode = Literal["off", "shadow", "on"]

_ON = frozenset({"1", "on", "true"})


def _mode(env: str) -> FlagMode:
    raw = os.environ.get(env, "0").strip().lower()
    if raw in _ON:
        return "on"
    if raw == "shadow":
        return "shadow"
    return "off"


SEED_CLUSTER_FILTER_ENV = "LEDGER_SEED_CLUSTER_FILTER"


def seed_cluster_filter_mode() -> FlagMode:
    """開設時の seed を claim との名前の関連で絞る (出力監査 11-28 P1)。

    値の読みは他の台帳の旗と同じ (0 / shadow / 1)。
    """
    return _mode(SEED_CLUSTER_FILTER_ENV)
