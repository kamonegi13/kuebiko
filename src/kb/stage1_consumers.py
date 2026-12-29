"""Stage 1 下流消費者ヘルパ (#2 業種補完・由来永続化・H-G S/N 前値隔離、KB-2-02)。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from src.cti.victim_country_fill import FILL_ARTICLE_TYPE, FILL_CATEGORIES
from src.kb.flags import emit_kb_shadow, kb_victim_sector_fill_mode
from src.kb.models import ResolutionContext
from src.kb.provenance import get_prev_values, record_provenance
from src.logging_config import get_logger

if TYPE_CHECKING:
    from src.kb.resolver import KnowledgeResolver

_log = get_logger(__name__)


def fill_victim_sector_with_kb(
    sector_canonical: str | None,
    sector_raw: str | None,
    *,
    article_type: str,
    category: str,
    victim_orgs: Sequence[str],
    article_id: str = "",
    kb: KnowledgeResolver | None = None,
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """消費者 #2: 業種が空/`uncategorized` の速報サイバー記事を KB 高信頼解決で補完する。

    - ``KB_VICTIM_SECTOR_FILL=0`` (既定) または ``kb is None`` では入力を無変更で返す。
    - ``local_override`` は ``allow_local_override=False`` で完全除外 (M-a)。
    - ``country_only`` (NTA) は業種を持たないため使わず、``kind=="entity"`` & ``high`` かつ
      非 NULL ``sector_canonical`` が全員一致するときのみ補完する。
    """
    mode = kb_victim_sector_fill_mode()
    if mode == "0" or kb is None:
        return sector_canonical, sector_raw, None
    if sector_canonical not in (None, "", "uncategorized"):
        return sector_canonical, sector_raw, None
    if article_type != FILL_ARTICLE_TYPE or category not in FILL_CATEGORIES:
        return sector_canonical, sector_raw, None

    orgs = [o.strip() for o in victim_orgs if o and o.strip()]
    if not orgs:
        return sector_canonical, sector_raw, None

    ctx = ResolutionContext(allow_local_override=False)
    sectors: set[str] = set()
    sources: set[str] = set()
    for org in orgs:
        res = kb.resolve_org(org, ctx=ctx)
        if (
            res.kind == "entity"
            and res.confidence == "high"
            and res.entity is not None
            and not res.entity.has_local_override
            and res.entity.sector_canonical
        ):
            sectors.add(res.entity.sector_canonical)
            sources.add(res.entity.field_sources.get("sector_canonical", "kb_wikidata"))

    if len(sectors) != 1:
        return sector_canonical, sector_raw, None
    chosen = next(iter(sectors))
    vsrc = f"kb_{sorted(sources)[0]}" if sources else "kb_wikidata"
    if mode == "shadow":
        emit_kb_shadow(
            "victim_sector",
            article_id=article_id,
            sector=chosen,
            rule="kb_org_sector_high",
            snapshot_id=kb.snapshot_id,
        )
        return sector_canonical, sector_raw, None

    prov = {
        "consumer": "victim_sector",
        "field": "victim_sector_canonical",
        "prev_value": sector_canonical,
        "new_value": chosen,
        "value_source": vsrc,
        "kb_rule": "kb_org_sector_high",
        "snapshot_id": kb.snapshot_id,
    }
    return chosen, "inferred:kb_org_sector_high", prov


def persist_article_kb_provenance(
    dedup_repo: Any,
    article_id: str,
    entries: Any,
) -> int:
    """`metadata["_kb_provenance"]` を永続表 `article_kb_provenance` へ書き出す (H-E / M-a)。"""
    if not isinstance(entries, list) or not entries:
        return 0
    connect_fn = getattr(dedup_repo, "_connect", None)
    if connect_fn is None:
        return 0
    written = 0
    try:
        with connect_fn() as con:
            for item in entries:
                if not isinstance(item, Mapping):
                    continue
                record_provenance(
                    con,
                    article_id=article_id,
                    consumer=str(item["consumer"]),
                    field=str(item["field"]),
                    prev_value=(
                        None if item.get("prev_value") is None else str(item["prev_value"])
                    ),
                    new_value=str(item["new_value"]),
                    value_source=str(item["value_source"]),
                    kb_rule=str(item["kb_rule"]),
                    snapshot_id=str(item.get("snapshot_id") or ""),
                )
                written += 1
    except Exception as exc:  # noqa: BLE001 — 由来記録失敗で記事永続化を止めない (H11)
        _log.debug("article_kb_provenance_write_failed", article_id=article_id, error=str(exc))
    return written


def apply_kb_sector_fill_boundary(
    sector_canonical: str | None,
    sector_raw: str | None,
    *,
    article_type: str,
    category: str,
    victim_orgs: Sequence[str],
    article_id: str,
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """`briefing.py` 境界用: 旗 ON/shadow 時に `get_default_resolver()` を DI して業種補完する。"""
    if kb_victim_sector_fill_mode() == "0":
        return sector_canonical, sector_raw, None
    from src.kb.resolver import get_default_resolver

    return fill_victim_sector_with_kb(
        sector_canonical,
        sector_raw,
        article_type=article_type,
        category=category,
        victim_orgs=victim_orgs,
        article_id=article_id,
        kb=get_default_resolver(),
    )


def restore_pre_kb_field_map(
    con: Any,
    article_ids: Sequence[str],
    field: str,
) -> dict[str, str | None]:
    """未検証 S/N プロンプト・ML 読取側へ KB 適用前の `prev_value` を返す (H-G)。"""
    return get_prev_values(con, article_ids, field)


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


def resolver_for_vendor_filter() -> KnowledgeResolver | None:
    """`persistence.py` 境界用: 消費者 #6 旗 ON/shadow 時に既定解決器を返す。"""
    from src.kb.flags import kb_vendor_noise_filter_mode

    if kb_vendor_noise_filter_mode() == "0":
        return None
    from src.kb.resolver import get_default_resolver

    return get_default_resolver()
