"""ATT&CK テクニック ID の検証・名前空間分類 (G-12 / KB-0-07)。

``data/cti/attack_techniques.json`` (Enterprise + ICS + Mobile、``replaced_by`` 付き旧 ID 含む)
が存在する場合は実カタログ照合を優先し、未取得環境 (CI 等) では範囲チェックへフォールバックする。
ICS (T0xxx) / Enterprise (T1xxx) の名前空間分類もここで提供する。
"""

from __future__ import annotations

import re

_TID_RE = re.compile(r"^T(\d{4})(?:\.\d{3})?$")
_TECH_BASE_MIN = 800
_TECH_BASE_MAX = 1699


def is_valid_technique_id(tid: str | None) -> bool:
    """ATT&CK technique ID が実カタログ (廃止済 replaced_by 含む) または範囲を満たすか (G-12)。"""
    if not tid:
        return False
    norm = tid.strip().upper()
    m = _TID_RE.match(norm)
    if m is None:
        return False
    from src.cti.attack_techniques import load_technique_catalog

    catalog = load_technique_catalog()
    if catalog:
        return norm in catalog
    return _TECH_BASE_MIN <= int(m.group(1)) <= _TECH_BASE_MAX


def is_ics_technique(tid: str | None) -> bool:
    """ICS ATT&CK テクニック (T0xxx) か。Enterprise (T1xxx) と名前空間で区別 (catalog 不要)。"""
    if not tid:
        return False
    m = _TID_RE.match(tid.strip().upper())
    if m is None:
        return False
    return m.group(1).startswith("0")
