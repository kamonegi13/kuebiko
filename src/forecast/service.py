"""forecast 補助: 日次バースト (burst.py) が使う PIR actor 照合と時刻の補正。

2026-12-18: 週次の言及数 spike を「予測」として記録・採点する経路
(``build_forecast`` / ``snapshot_and_verify_indicators`` / 指標の的中判定) は、根拠に乏しい
(的中 27.7%・統計の外挿にすぎない) ため廃止した。日次バーストは観測としてのみ残る。
"""

from __future__ import annotations

from datetime import UTC, datetime

from src.logging_config import get_logger

_log = get_logger(__name__)


def _aware(dt: datetime) -> datetime:
    """naive datetime を UTC とみなして aware 化する (backend 差の防御)。"""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _load_enabled_pir_actor_names() -> list[tuple[str, str]]:
    """enabled PIR の actor signal を ``[(pir_id, actor_name_low), ...]`` で返す。

    PIR システム障害時は空 (= 既存の PIR 非依存挙動)。
    """
    try:
        from src.pir.integration import get_pir_config

        out: list[tuple[str, str]] = []
        for pir in get_pir_config().priorities:
            if not pir.enabled:
                continue
            for name in pir.strong_signals.actors:
                nl = str(name).lower().strip()
                if len(nl) >= 3:
                    out.append((pir.id, nl))
        return out
    except Exception as e:  # noqa: BLE001 — PIR 障害で forecast を壊さない
        _log.warning("forecast_pir_names_load_failed", error=str(e))
        return []


def _match_pirs_for_value(value: str, pir_names: list[tuple[str, str]]) -> list[str]:
    """forecast の actor value (entity 名) を PIR actor 名と双方向 word-boundary 照合。

    ③ Threats と同一の境界規則 (``_alias_pattern``) で "Lazarus"⇄"Lazarus Group" を
    一致させつつ "Grumman"→GRU 型の誤帰属を防ぐ。
    """
    vlow = (value or "").lower().strip()
    if not vlow or not pir_names:
        return []
    from src.cti.actor_normalizer import _alias_pattern

    hits: set[str] = set()
    for pir_id, nl in pir_names:
        if (nl in vlow and _alias_pattern(nl).search(vlow)) or (
            vlow in nl and _alias_pattern(vlow).search(nl)
        ):
            hits.add(pir_id)
    return sorted(hits)
