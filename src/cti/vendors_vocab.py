"""公開 IT ベンダ / 正規 AI プラットフォーム / 非アクター固有名の SSoT ローダ (G-08)。

正本は ``config/cti/vendors.yaml``。3 カテゴリ (``vendors`` / ``ai_platforms`` /
``non_actor_orgs``) を厳密分離して読み出す。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from src.logging_config import get_logger

_log = get_logger(__name__)

_DEFAULT_VENDORS_YAML = Path(__file__).resolve().parents[2] / "config" / "cti" / "vendors.yaml"


@dataclass(frozen=True)
class VendorsVocab:
    """config/cti/vendors.yaml の 3 区分語彙。"""

    vendors: frozenset[str]
    ai_platforms: tuple[str, ...]
    non_actor_names: frozenset[str]


@lru_cache(maxsize=4)
def load_vendors_vocab(path: Path = _DEFAULT_VENDORS_YAML) -> VendorsVocab:
    """``config/cti/vendors.yaml`` を読み込み、3 区分を返す (読取失敗時は空集合)。"""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        _log.warning("vendors_yaml_unreadable", path=str(path), error=str(e))
        return VendorsVocab(frozenset(), (), frozenset())
    if not isinstance(raw, dict):
        return VendorsVocab(frozenset(), (), frozenset())

    vendors = frozenset(
        str(v).strip().lower() for v in (raw.get("vendors") or []) if str(v).strip()
    )
    ai_platforms = tuple(str(a).strip() for a in (raw.get("ai_platforms") or []) if str(a).strip())
    non_actor_sec = raw.get("non_actor_orgs") or {}
    non_actor_raw: list[str] = []
    if isinstance(non_actor_sec, dict):
        for bucket in ("from_vendors", "extra"):
            non_actor_raw.extend(str(x).strip().lower() for x in (non_actor_sec.get(bucket) or []))
    elif isinstance(non_actor_sec, list):
        non_actor_raw.extend(str(x).strip().lower() for x in non_actor_sec)
    non_actor_names = frozenset(x for x in non_actor_raw if x)
    return VendorsVocab(vendors=vendors, ai_platforms=ai_platforms, non_actor_names=non_actor_names)
