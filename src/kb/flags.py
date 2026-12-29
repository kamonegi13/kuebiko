"""Stage 1 下流消費者向け `KB_*` 実行時フラグの統一読出ヘルパ (KB-2-01)。"""

from __future__ import annotations

from typing import Any, Literal

from src.kb.collision import redact_entity_id
from src.logging_config import get_logger
from src.tools import env

_log = get_logger(__name__)
FlagMode = Literal["0", "shadow", "1"]


def emit_kb_shadow(consumer: str, **payload: Any) -> None:
    """下流 10 消費者の共通 shadow イベントを記録する (H12: local: 自動マスク)。"""
    safe: dict[str, Any] = {"consumer": consumer}
    for k, v in payload.items():
        if isinstance(v, str) and v.startswith("local:"):
            safe[k] = redact_entity_id(v)
        else:
            safe[k] = v
    _log.info("kb_consumer_shadow", **safe)


def _parse_mode(raw: str) -> FlagMode:
    v = raw.strip().lower()
    if v in ("1", "true", "on", "yes"):
        return "1"
    if v == "shadow":
        return "shadow"
    return "0"


def kb_victim_country_fill_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_VICTIM_COUNTRY_FILL", "0"))


def kb_victim_sector_fill_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_VICTIM_SECTOR_FILL", "0"))


def kb_japan_evidence_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_JAPAN_EVIDENCE", "0"))


def kb_org_alias_merge_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_ORG_ALIAS_MERGE", "0"))


def kb_victim_domain_filter_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_VICTIM_DOMAIN_FILTER", "0"))


def kb_vendor_noise_filter_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_VENDOR_NOISE_FILTER", "0"))


def kb_grounding_aliases_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_GROUNDING_ALIASES", "0"))


def kb_ingest_jp_hint_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_INGEST_JP_HINT", "0"))


def kb_geo_org_hq_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_GEO_ORG_HQ", "0"))


def kb_stix_canonical_org_mode() -> FlagMode:
    return _parse_mode(env.flag("KB_STIX_CANONICAL_ORG", "0"))
