"""注目すべき脆弱性の閲覧 API (閲覧系 = 匿名の公開面でも読める。本文を含まない)。"""

from __future__ import annotations

import threading
import time
from typing import Any

from fastapi import APIRouter

from src.logging_config import get_logger

_log = get_logger(__name__)

vulnerabilities_api = APIRouter(prefix="/api/v1/vulnerabilities", tags=["vulnerabilities"])

_TTL_SECONDS = 300.0
_cache: list[tuple[float, dict[str, Any]]] = []
_lock = threading.Lock()
_refreshing = threading.Event()


def _compute_notable() -> dict[str, Any]:
    from src.ui.services.vuln_notable_page import build_notable_vulnerabilities

    return build_notable_vulnerabilities()


def _trigger_refresh() -> None:
    if _refreshing.is_set():
        return
    _refreshing.set()

    def _run() -> None:
        try:
            data = _compute_notable()
            with _lock:
                _cache[:] = [(time.monotonic(), data)]
        except Exception as e:  # noqa: BLE001 — 裏更新失敗時は前の結果を返し続ける
            _log.warning("notable_vulnerabilities_bg_refresh_failed", error=str(e))
        finally:
            _refreshing.clear()

    threading.Thread(target=_run, name="notable-vuln-refresh", daemon=True).start()


def warm_notable_vulnerabilities() -> None:
    """起動時ウォームアップ用。初回表示の待ちを吸収する。"""
    try:
        get_notable_vulnerabilities()
    except Exception as e:  # noqa: BLE001
        _log.warning("notable_vulnerabilities_warm_failed", error=str(e))


@vulnerabilities_api.get("/notable")
def get_notable_vulnerabilities() -> dict[str, Any]:
    """全件の注目カード (階層順) と、階層ごと・日本関連・新規の件数 (SWR キャッシュ付き)。"""
    with _lock:
        entry = _cache[0] if _cache else None
    if entry is not None:
        if time.monotonic() - entry[0] >= _TTL_SECONDS:
            _trigger_refresh()
        return entry[1]
    with _lock:
        if _cache:
            return _cache[0][1]
        data = _compute_notable()
        _cache[:] = [(time.monotonic(), data)]
        return data


@vulnerabilities_api.get("/asset-watchlist")
def get_asset_watchlist() -> dict[str, Any]:
    """組織固有の (vendor, product, criticality) 資産ウォッチリストを返す (Step C / 4B)。"""
    from src.cti.asset_watchlist import load_asset_watchlist

    assets = load_asset_watchlist()
    return {
        "assets": [
            {
                "vendor": a.vendor,
                "product": a.product,
                "criticality": a.criticality,
                "aliases": list(a.aliases),
            }
            for a in assets
        ]
    }


@vulnerabilities_api.post("/asset-watchlist")
def update_asset_watchlist(payload: dict[str, Any]) -> dict[str, Any]:
    """資産ウォッチリストを config_store へ版保存する (ローカル専用)。"""
    from src.cti.asset_watchlist import WatchlistAsset, save_asset_watchlist

    raw_assets = payload.get("assets")
    if not isinstance(raw_assets, list):
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail="assets must be a list")
    parsed: list[WatchlistAsset] = []
    for item in raw_assets:
        if not isinstance(item, dict):
            continue
        vendor = str(item.get("vendor") or "").strip()
        product = str(item.get("product") or "").strip()
        if not vendor or not product:
            continue
        crit = str(item.get("criticality") or "high").strip().lower()
        raw_aliases = item.get("aliases") or ()
        aliases = tuple(str(a).strip() for a in raw_aliases if str(a).strip())
        parsed.append(
            WatchlistAsset(vendor=vendor, product=product, criticality=crit, aliases=aliases)
        )
    note = str(payload.get("note") or "").strip()
    version = save_asset_watchlist(parsed, note=note)
    return {"version": version, "count": len(parsed)}
