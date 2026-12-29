"""Stage 1 下流消費者ヘルパ (#4 別名統合・#5 被害ドメイン除外・#9 地図 ORG_HQ)。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.kb.resolver import KnowledgeResolver


def build_kb_same_entity_alias_mapping(
    raw_names: Sequence[str],
    *,
    kb: KnowledgeResolver,
) -> dict[str, str]:
    """消費者 #4 (C3): `same_entity` (同一 cluster_id かつ high) のみを `AliasMap` 辞書へ変換。

    ⚠ `related_org` (親子/改称) は絶対にここへ入れない (推移閉包による誤統合防止)。
    """
    from src.cti.dedup_v2 import org_keys

    by_cluster: dict[str, list[str]] = {}
    for name in raw_names:
        if not name or not name.strip():
            continue
        res = kb.resolve_org(name)
        if res.kind != "entity" or res.confidence != "high" or res.entity is None:
            continue
        keys = org_keys([name])
        if not keys:
            continue
        by_cluster.setdefault(res.entity.cluster_id, []).extend(sorted(keys))

    mapping: dict[str, str] = {}
    for keys_list in by_cluster.values():
        uniq = sorted(set(keys_list))
        if len(uniq) < 2:
            continue
        rep = uniq[0]
        for k in uniq[1:]:
            mapping[k] = rep
    return mapping


def kb_related_org_relaxes_veto(
    name_a: str,
    name_b: str,
    *,
    kb: KnowledgeResolver | None,
) -> bool:
    """消費者 #4 (C3): `related_org` (1 ホップ親子/改称) は AN-20 拒否緩和にのみ使用。"""
    from src.kb.flags import kb_org_alias_merge_mode

    if kb is None or kb_org_alias_merge_mode() != "1":
        return False
    return kb.related_org(name_a, name_b)[0]


def resolver_for_domain_filter() -> KnowledgeResolver | None:
    """`persistence.py` 境界用: 消費者 #5 旗 ON/shadow 時に既定解決器を返す。"""
    from src.kb.flags import kb_victim_domain_filter_mode

    if kb_victim_domain_filter_mode() == "0":
        return None
    from src.kb.resolver import get_default_resolver

    return get_default_resolver()


_ORG_HQ_CACHE: dict[tuple[str, str | None], tuple[float, Any]] = {}
_ORG_HQ_CACHE_TTL_SEC = 60.0


def append_kb_org_hq_points(
    con: Any,
    buckets: dict[tuple[float, float, str], dict[str, Any]],
    *,
    resolved_article_ids: set[str],
    org_rows: Sequence[Mapping[str, Any]],
    title_limit: int = 10,
    kb: KnowledgeResolver | None = None,
) -> int:
    """消費者 #9 (`KB_GEO_ORG_HQ`): city/admin1 未解決記事を KB 組織本社座標で補完する。"""
    import time

    from src.cti.geocoder import Geocoder
    from src.kb.flags import emit_kb_shadow, kb_geo_org_hq_mode

    mode = kb_geo_org_hq_mode()
    if mode == "0":
        return 0
    resolver = kb
    use_cache = kb is None

    def _get_resolver() -> KnowledgeResolver:
        nonlocal resolver
        if resolver is None:
            if con is not None:
                import sqlite3 as _sqlite3
                from typing import Literal

                from src.kb.resolver import KnowledgeResolver as KBResolver
                from src.kb.store import KBStore

                dialect: Literal["postgres", "sqlite"] = (
                    "sqlite" if isinstance(con, _sqlite3.Connection) else "postgres"
                )
                resolver = KBResolver(
                    KBStore(shared_con=con, dialect=dialect, allow_local_overrides=False)
                )
            else:
                from src.kb.resolver import get_default_resolver

                resolver = get_default_resolver()
        return resolver

    now = time.monotonic()
    local_memo: dict[tuple[str, str | None], Any] = {}
    added = 0
    seen_art: set[str] = set()
    for r in org_rows:
        aid = str(r["article_id"])
        if aid in resolved_article_ids or aid in seen_art:
            continue
        raw_name = str(r["raw_name"] or "").strip()
        if not raw_name:
            continue
        iso = str(r["iso"] or "").strip().upper() or None
        ckey = (raw_name.lower(), iso)
        if ckey in local_memo:
            pt = local_memo[ckey]
        elif use_cache and (cached := _ORG_HQ_CACHE.get(ckey)) is not None and cached[0] > now:
            pt = cached[1]
            local_memo[ckey] = pt
        else:
            pt = Geocoder.org_from_kb(raw_name, country_hint=iso, kb=_get_resolver())
            local_memo[ckey] = pt
            if use_cache:
                _ORG_HQ_CACHE[ckey] = (now + _ORG_HQ_CACHE_TTL_SEC, pt)
        if pt is None:
            continue
        seen_art.add(aid)
        added += 1
        if mode == "shadow":
            continue
        key = (round(pt.lat, 4), round(pt.lon, 4), pt.precision.value)
        bucket = buckets.setdefault(
            key,
            {
                "lat": pt.lat,
                "lon": pt.lon,
                "precision": pt.precision.value,
                "count": 0,
                "titles": [],
                "article_ids": [],
            },
        )
        bucket["count"] = int(bucket["count"]) + 1
        titles: list[str] = bucket["titles"]
        if len(titles) < title_limit:
            titles.append(str(r["title"] or aid))
            article_ids: list[str] = bucket["article_ids"]
            article_ids.append(aid)
    if mode == "shadow" and added > 0:
        emit_kb_shadow("geo_org_hq", candidates=added)
        return 0
    return added


_ORG_HQ_SNAPSHOT_CACHE: dict[
    tuple[Any, ...], tuple[float, list[tuple[str, float, float, str]]]
] = {}


def append_kb_org_hq_points_cached(
    con: Any,
    buckets: dict[tuple[float, float, str], dict[str, Any]],
    *,
    cache_key: tuple[Any, ...],
    resolved_article_ids: set[str],
    fetch_org_rows: Any,
    title_limit: int = 10,
) -> int:
    """`sub_country_points` 向け 60s TTL キャッシュ付き ORG_HQ 追記 (地図 API 遅延 +10% 以内)。"""
    import time

    from src.kb.flags import emit_kb_shadow, kb_geo_org_hq_mode

    mode = kb_geo_org_hq_mode()
    if mode == "0":
        return 0
    now = time.monotonic()
    cached = _ORG_HQ_SNAPSHOT_CACHE.get(cache_key)
    if cached is not None and cached[0] > now:
        entries = cached[1]
    else:
        tmp_buckets: dict[tuple[float, float, str], dict[str, Any]] = {}
        org_rows = fetch_org_rows()
        append_kb_org_hq_points(
            con,
            tmp_buckets,
            resolved_article_ids=resolved_article_ids,
            org_rows=org_rows,
            title_limit=10000,
        )
        entries = []
        for (lat, lon, _prec), b in tmp_buckets.items():
            for aid, title in zip(b["article_ids"], b["titles"], strict=False):
                entries.append((str(aid), float(lat), float(lon), str(title)))
        _ORG_HQ_SNAPSHOT_CACHE[cache_key] = (now + _ORG_HQ_CACHE_TTL_SEC, entries)
    if mode == "shadow":
        if entries:
            emit_kb_shadow("geo_org_hq", candidates=len(entries))
        return 0
    added = 0
    for aid, lat, lon, title in entries:
        if aid in resolved_article_ids:
            continue
        key = (lat, lon, "org_hq")
        bucket = buckets.setdefault(
            key,
            {
                "lat": lat,
                "lon": lon,
                "precision": "org_hq",
                "count": 0,
                "titles": [],
                "article_ids": [],
            },
        )
        bucket["count"] = int(bucket["count"]) + 1
        if len(bucket["titles"]) < title_limit:
            bucket["titles"].append(title)
            bucket["article_ids"].append(aid)
        added += 1
    return added
