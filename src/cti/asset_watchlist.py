"""組織固有の ``(vendor, product, criticality)`` 資産ウォッチリスト (Step C / 4B / H13)。

- SSoT は ``config_store`` の key=``asset_watchlist`` (ローカル専用書込、版履歴・revert 対応)。
- NVD CPE 付与遅延を補完するため、CNA/NVD affected 製品リストと記事表題・要約テキスト双方の
  単語境界照合を併用する。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.storage import config_store

ASSET_WATCHLIST_KEY = "asset_watchlist"
VALID_CRITICALITIES: frozenset[str] = frozenset({"critical", "high", "medium", "low"})


@dataclass(frozen=True)
class WatchlistAsset:
    vendor: str
    product: str
    criticality: str = "high"
    aliases: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return f"{self.vendor}/{self.product}"


def _norm_token(raw: object) -> str:
    return " ".join(str(raw or "").strip().split())


def _parse_assets(raw: Any) -> tuple[WatchlistAsset, ...]:
    if not isinstance(raw, list):
        return ()
    out: list[WatchlistAsset] = []
    seen: set[tuple[str, str]] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        vendor = _norm_token(item.get("vendor"))
        product = _norm_token(item.get("product"))
        if not vendor or not product:
            continue
        key = (vendor.casefold(), product.casefold())
        if key in seen:
            continue
        seen.add(key)
        crit = _norm_token(item.get("criticality") or "high").lower()
        if crit not in VALID_CRITICALITIES:
            crit = "high"
        raw_aliases = item.get("aliases") or ()
        aliases = tuple(
            a
            for a in (_norm_token(x) for x in raw_aliases)
            if a and a.casefold() != product.casefold()
        )
        out.append(
            WatchlistAsset(vendor=vendor, product=product, criticality=crit, aliases=aliases)
        )
    return tuple(out)


def load_asset_watchlist(*, db_path: Path | None = None) -> tuple[WatchlistAsset, ...]:
    """``config_store`` から資産ウォッチリストを読み込む (未設定時は空タプル)。"""
    raw = config_store.get_config(ASSET_WATCHLIST_KEY, db_path=db_path)
    return _parse_assets(raw)


def save_asset_watchlist(
    assets: Sequence[WatchlistAsset],
    *,
    note: str = "",
    db_path: Path | None = None,
) -> int:
    """資産ウォッチリストを ``config_store`` へ版保存する。"""
    payload = [
        {
            "vendor": a.vendor,
            "product": a.product,
            "criticality": a.criticality if a.criticality in VALID_CRITICALITIES else "high",
            "aliases": list(a.aliases),
        }
        for a in assets
        if a.vendor.strip() and a.product.strip()
    ]
    return config_store.save_config(ASSET_WATCHLIST_KEY, payload, note=note, db_path=db_path)


def _token_re(term: str) -> re.Pattern[str]:
    esc = re.escape(term)
    if term.isascii():
        return re.compile(rf"\b{esc}\b", re.IGNORECASE)
    return re.compile(esc)


def match_watchlist_assets(
    title: str,
    summary: str = "",
    *,
    assets: Sequence[WatchlistAsset],
    cna_products: Iterable[str] = (),
) -> tuple[WatchlistAsset, ...]:
    """記事テキストおよび CNA/NVD 製品名群に対してウォッチリスト該当資産を返す。"""
    if not assets:
        return ()
    hay_text = f"{title} {summary[:600]}"
    cna_blob = " ".join(str(p or "").strip() for p in cna_products if p and str(p).strip())
    hay_all = f"{cna_blob}\n{hay_text}" if cna_blob else hay_text

    hits: list[WatchlistAsset] = []
    for asset in assets:
        prod_pat = _token_re(asset.product)
        vend_pat = _token_re(asset.vendor)
        alias_hit = any(_token_re(al).search(hay_all) for al in asset.aliases)
        if alias_hit:
            hits.append(asset)
            continue
        if not prod_pat.search(hay_all):
            continue
        # 短い一般語 (<=3 文字: "IOS", "NX", "PAN" 等) は vendor 共起を必須にして誤爆を抑止
        if len(asset.product) <= 3 and not vend_pat.search(hay_all):
            continue
        hits.append(asset)
    return tuple(hits)


__all__ = [
    "ASSET_WATCHLIST_KEY",
    "VALID_CRITICALITIES",
    "WatchlistAsset",
    "load_asset_watchlist",
    "match_watchlist_assets",
    "save_asset_watchlist",
]
