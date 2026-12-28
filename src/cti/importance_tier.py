"""実効重要度ティア (M9b / AN-05)。

triage の重要度 (``high`` / ``medium`` / ``low``) を「上げるだけ」で V2 (深刻さ × 関連性) と
統合する SSoT。下げる変更は一切行わない。
"""

from __future__ import annotations

from typing import Literal

from src.cti.importance_v2 import importance_level
from src.tools import env

Tier = Literal["high", "medium", "low"]

_TIER_RANK: dict[str, int] = {"low": 0, "medium": 1, "high": 2}
_RANK_TO_TIER: dict[int, Tier] = {0: "low", 1: "medium", 2: "high"}


def _v2_floor(severity: str | None, relevant: bool) -> Tier | None:
    sev: Literal["S3", "S2", "S1"] | None = None
    if severity == "S3":
        sev = "S3"
    elif severity == "S2":
        sev = "S2"
    elif severity == "S1":
        sev = "S1"
    lvl = importance_level(sev, relevant)
    if lvl is None:
        return None
    if lvl == 1:
        return "high"
    if lvl in (2, 3):
        return "medium"
    return "low"


def effective_tier(triage: str, severity: str | None, relevant: bool) -> str:
    """triage と V2 の下限の大きい方を返す。下げない。triage が ``''`` で V2 も無ければ ``''``。"""
    t = (triage or "").strip().lower()
    t_rank = _TIER_RANK.get(t)
    floor = _v2_floor(severity, relevant)
    f_rank = _TIER_RANK.get(floor) if floor is not None else None
    if t_rank is None and f_rank is None:
        return ""
    if t_rank is None:
        assert f_rank is not None
        return _RANK_TO_TIER[f_rank]
    if f_rank is None:
        return _RANK_TO_TIER[t_rank]
    return _RANK_TO_TIER[max(t_rank, f_rank)]


DEFAULT_TIER_CONSUMERS = "digest,focus,solo,search,map,public"


def tier_consumer_enabled(consumer: str) -> bool:
    """旗 ``IMPORTANCE_TIER_CONSUMERS`` (カンマ区切り) に ``consumer`` が含まれるか (AN-05)。"""
    raw = env.flag("IMPORTANCE_TIER_CONSUMERS", DEFAULT_TIER_CONSUMERS)
    if not raw:
        return False
    names = {part.strip().lower() for part in raw.split(",") if part.strip()}
    return consumer.strip().lower() in names


__all__ = ["Tier", "effective_tier", "tier_consumer_enabled"]
