"""注目すべき脆弱性の閲覧 API (閲覧系 = 匿名の公開面でも読める。本文を含まない)。"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter

vulnerabilities_api = APIRouter(prefix="/api/v1/vulnerabilities", tags=["vulnerabilities"])

_TTL_SECONDS = 60.0
_cache: list[tuple[float, dict[str, Any]]] = []


@vulnerabilities_api.get("/notable")
def get_notable_vulnerabilities() -> dict[str, Any]:
    """全件の注目カード (階層順) と、階層ごと・日本関連・新規の件数。"""
    from src.ui.services.vuln_notable_page import build_notable_vulnerabilities

    now = time.monotonic()
    if _cache and now - _cache[0][0] < _TTL_SECONDS:
        return _cache[0][1]
    data = build_notable_vulnerabilities()
    _cache[:] = [(now, data)]
    return data
