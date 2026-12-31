"""脅威マップ API (Phase 3)。

蓄積した victim_country / actor 帰属を地図プロット用に集約して返す read-only endpoint。
集計は ``src/ui/services/geo_cyber_map.py``、描画は frontend の自前 SVG (外部タイル/geo
ライブラリ非依存、CLAUDE.md エアギャップ原則)。counts のみ返すため secret 非露出 →
READ_ONLY instance でも安全。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response

from src.ui.services.swr_cache import SwrCache

geo_api = APIRouter(prefix="/api/v1/geo", tags=["geo"])

# 集計はやや重い (全 posted 記事スキャン) ので 5 分 TTL + SWR キャッシュ。
_cyber_map_cache: SwrCache[tuple[int, str, str, str, str, str], dict[str, Any]] = SwrCache(
    name="geo-cyber-map", fresh_seconds=300.0, max_entries=64
)
_sub_country_cache: SwrCache[tuple[int, str, str, str, str], dict[str, Any]] = SwrCache(
    name="geo-sub-country", fresh_seconds=300.0, max_entries=64
)
_theatre_corr_cache: SwrCache[tuple[int, int], dict[str, Any]] = SwrCache(
    name="geo-theatre-corr", fresh_seconds=300.0, max_entries=16
)

_THREAT_CLASSES = ("all", "ransomware", "other")


def _norm_class(value: str) -> str:
    """threat_class を allowlist に正規化 (任意文字列を SQL に流さない)。"""
    v = value.strip().lower()
    return v if v in _THREAT_CLASSES else "all"


_SOURCE_STATUSES = ("all", "posted", "collected")


def _norm_source_status(value: str) -> str:
    """source_status を allowlist に正規化 (報道=posted / 台帳=collected / すべて)。"""
    v = value.strip().lower()
    return v if v in _SOURCE_STATUSES else "all"


_IMPORTANCE = ("all", "medium_up", "high")


def _norm_importance(value: str) -> str:
    """min_importance を allowlist に正規化 (意義の地図 = 重要度しきい値)。"""
    v = value.strip().lower()
    return v if v in _IMPORTANCE else "all"


# 地域フィルタの ISO 上限 (欧州でも ~30、暴走/超長クエリ防止)。
_MAX_REGION_ISOS = 80


def _parse_isos(value: str) -> list[str]:
    """カンマ区切りの ISO3166-1 alpha-2 を検証して返す (任意文字列を SQL に流さない)。"""
    out: list[str] = []
    for tok in value.split(","):
        code = tok.strip().upper()
        if len(code) == 2 and code.isalpha():
            out.append(code)
        if len(out) >= _MAX_REGION_ISOS:
            break
    return out


_DOMAINS = ("cyber", "geopolitical")


def _norm_domain(value: str) -> str:
    """domain を allowlist に正規化 (cyber / geopolitical)。"""
    v = value.strip().lower()
    return v if v in _DOMAINS else "cyber"


# PMESII 直交フィルタ (地政学レイヤー用): all / 8 軸。任意文字列を SQL に流さない。
_PMESII = ("all", "p", "m", "e", "s", "i_infra", "i_cyber", "p_env", "t")


def _norm_pmesii(value: str) -> str:
    """pmesii 軸を allowlist に正規化 (地政学レイヤーの領域フィルタ、色=動機 と直交)。"""
    v = value.strip().lower()
    return v if v in _PMESII else "all"


@geo_api.get("/cyber-map")
def get_cyber_map(
    days: int = Query(default=30, ge=0, le=365),
    threat_class: str = Query(default="all"),
    source_status: str = Query(default="all"),
    min_importance: str = Query(default="all"),
    pmesii: str = Query(default="all"),
    time_basis: str = Query(default="report"),
) -> dict[str, Any]:
    """国別 被害件数バブル + 地政学イベント(動機色) + カバレッジ信頼層 + 盤外件数を返す。

    ``days=0`` は全期間。``threat_class`` = all / ransomware / other で被害を絞る
    (ransomware = ransomware.live 由来 + 攻撃者が ransom_group)。``source_status`` = all /
    posted(報道) / collected(台帳) で収集経路を絞る。``min_importance`` = all / medium_up /
    high で「意義の地図」(重要度しきい値、cyber)。``pmesii`` = all / p..t で地政学レイヤーを
    領域で直交フィルタ (色=動機 intent と直交)。read-only・counts のみ。
    """
    from src.ui.services.geo_cyber_map import build_cyber_map

    window = max(0, min(365, days))
    cls = _norm_class(threat_class)
    src = _norm_source_status(source_status)
    imp = _norm_importance(min_importance)
    pm = _norm_pmesii(pmesii)
    tb = "event" if time_basis == "event" else "report"
    key = (window, cls, src, imp, pm, tb)
    return _cyber_map_cache.get_or_compute(
        key,
        lambda: build_cyber_map(
            window_days=window or None,
            threat_class=cls,
            source_status=src,
            min_importance=imp,
            pmesii=pm,
            time_basis=tb,
        ),
    )


@geo_api.get("/sub-country-points")
def get_sub_country_points(
    days: int = Query(default=30, ge=0, le=365),
    threat_class: str = Query(default="all"),
    source_status: str = Query(default="all"),
    min_importance: str = Query(default="all"),
    time_basis: str = Query(default="report"),
) -> dict[str, Any]:
    """victim_city を CITY/ADMIN1 tier で解決した精密点 (都市・州県ピン) を返す。

    国バブル (``/cyber-map``) とは別レイヤーで、国集計のレスポンスには一切影響しない。
    フィルタは cyber バブルと同じ集合 (threat_class/source_status/min_importance/time_basis)
    に揃えており、``domain``/``pmesii`` は無い (victim_city は cyber-attack 記事の被害地の
    ため地政学レイヤーとは無関係)。read-only・counts + タイトル(最大5件)のみ返す。
    """
    from src.ui.services.geo_cyber_map import sub_country_points

    window = max(0, min(365, days))
    cls = _norm_class(threat_class)
    src = _norm_source_status(source_status)
    imp = _norm_importance(min_importance)
    tb = "event" if time_basis == "event" else "report"
    key = (window, cls, src, imp, tb)
    return _sub_country_cache.get_or_compute(
        key,
        lambda: sub_country_points(
            window_days=window or None,
            threat_class=cls,
            source_status=src,
            min_importance=imp,
            time_basis=tb,
        ),
    )


@geo_api.get("/trend")
def get_trend(
    days: int = Query(default=30, ge=0, le=365),
    threat_class: str = Query(default="all"),
    group_by: str = Query(default="country"),
    domain: str = Query(default="cyber"),
    source_status: str = Query(default="all"),
    isos: str = Query(default=""),
    min_importance: str = Query(default="all"),
    pmesii: str = Query(default="all"),
) -> dict[str, Any]:
    """被害/事象の日次件数推移を国別/セクター別 上位系列で返す (地図下グラフ)。

    ``isos`` (カンマ区切り ISO3166-1 alpha-2) 指定で地域に絞る (P2 地域ブラッシング)。
    ``min_importance`` で意義しきい値 (cyber)、``pmesii`` で領域フィルタ (geopolitical)。read-only。
    """
    from src.ui.services.geo_cyber_map import trend

    gb = group_by if group_by in ("country", "sector") else "country"
    region_isos = _parse_isos(isos) if isos else None
    return trend(
        window_days=(max(0, min(365, days)) or None),
        threat_class=_norm_class(threat_class),
        group_by=gb,
        domain=_norm_domain(domain),
        source_status=_norm_source_status(source_status),
        isos=region_isos,
        min_importance=_norm_importance(min_importance),
        pmesii=_norm_pmesii(pmesii),
    )


@geo_api.get("/country/{iso}")
def get_country_articles(
    iso: str,
    request: Request = None,  # type: ignore[assignment]
    response: Response = None,  # type: ignore[assignment]
    days: int = Query(default=30, ge=0, le=365),
    threat_class: str = Query(default="all"),
    domain: str = Query(default="cyber"),
    source_status: str = Query(default="all"),
    min_importance: str = Query(default="all"),
    pmesii: str = Query(default="all"),
) -> dict[str, Any]:
    """指定国の 被害/事象 記事を新しい順で返す (バブル/ダイヤ click-to-drill)。read-only。"""
    from src.export.public_safety_query import (
        filter_articles_payload_public_safe,
        is_public_safe_request,
        mark_public_safe_applied,
    )
    from src.storage.run_history import RunHistoryRepository
    from src.ui.services.geo_cyber_map import country_articles

    code = iso.strip().upper()
    if not (len(code) == 2 and code.isalpha()):
        raise HTTPException(status_code=400, detail="iso は ISO 3166-1 alpha-2")
    payload = country_articles(
        code,
        window_days=(max(0, min(365, days)) or None),
        threat_class=_norm_class(threat_class),
        domain=_norm_domain(domain),
        source_status=_norm_source_status(source_status),
        min_importance=_norm_importance(min_importance),
        pmesii=_norm_pmesii(pmesii),
    )
    if is_public_safe_request(request):
        repo = (
            getattr(request.app.state, "repo", None)
            if request is not None and hasattr(request, "app")
            else None
        ) or RunHistoryRepository()
        payload = filter_articles_payload_public_safe(repo, payload)
        mark_public_safe_applied(response)
    return payload


@geo_api.get("/theatre-correlation")
def get_theatre_correlation(
    window_days: int = Query(default=14, ge=7, le=28),
    baseline_days: int = Query(default=90, ge=14, le=180),
) -> dict[str, Any]:
    """P4-07: 戦域別 ±14 日並列相関 (軍事・地政学動向 × サイバー事案、EVENT_TS_EXPR 錨)。"""
    from src.ui.services.theatre_correlation import build_theatre_correlation

    win = max(7, min(28, window_days))
    base = max(win, min(180, baseline_days))
    return _theatre_corr_cache.get_or_compute(
        (win, base),
        lambda: build_theatre_correlation(window_days=win, baseline_days=base),
    )
