"""NVD CPE キャッシュ (data/cache/nvd_cache.json) → KB ベンダー・製品投入 (KB-1-03 / H7・C-A・M-c)。

設計契約:
- 実行時通信ゼロ: 既存 ``data/cache/nvd_cache.json`` のみを読む。
- H7: ``n/a`` / ``unknown`` / 短語 / 個人名パターン / ``vendors.yaml`` の ``non_actor_orgs`` を
  ``entity_kind='vendor'`` に混ぜない。
- C-A: 統一 ID 体系 ``vendor:<norm_key>``・``prod:<vendor_key>:<prod_key>`` を使い、
  再投入時に既存の ``cluster_id`` (``same_as`` 統合済) を上書き破壊しない。
- M-c: ``sync_nvd_kb_safely()`` は ``mitre-actor-sync`` の ``finally`` から呼ばれ、
  MITRE 失敗でも実行され、逆に NVD 失敗でもジョブ全体を失敗させない。
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.cti.vendors_vocab import load_vendors_vocab
from src.kb.normalize import NORM_VERSION, org_match_key
from src.logging_config import get_logger

_log = get_logger(__name__)

DEFAULT_NVD_CACHE_PATH = Path("data/cache/nvd_cache.json")
NVD_PRIORITY = 50
NVD_LICENSE = "NVD: US Govt Public Domain / CVE.org: CVE Program Terms of Use"
MIN_TOKEN_LEN = 3

_NOISE_TOKENS: frozenset[str] = frozenset(
    {
        "n/a",
        "na",
        "none",
        "null",
        "unknown",
        "unspecified",
        "various",
        "multiple",
        "other",
        "vendor",
        "product",
        "project",
        "author",
        "developer",
        "maintainer",
        "linux",
        "windows",
        "android",
        "ios",
    }
)
# GitHub 個人ハンドル / 人名らしい単純 2 語 (企業語・技術語を含まない) を除外する控えめフィルタ
_HANDLE_RE = re.compile(r"^[a-z0-9]+[-_][a-z0-9]+[-_][a-z0-9]+$")


@dataclass(frozen=True)
class NvdBundle:
    entities: tuple[dict[str, Any], ...]
    aliases: tuple[tuple[str, str, str, str, str, int], ...]
    relations: tuple[tuple[str, str, str, str, str], ...]
    vendor_count: int
    product_count: int


def _non_vendor_non_actors() -> frozenset[str]:
    """vendors.yaml の non_actor_orgs のうち、純粋ベンダ (vendors) に属さない集合 (H7)。"""
    vocab = load_vendors_vocab()
    pure_non_actors = vocab.non_actor_names - vocab.vendors
    return frozenset(k for name in pure_non_actors if (k := org_match_key(name)))


def _clean_vendor_name(raw: str, *, blocked_keys: frozenset[str]) -> tuple[str, str] | None:
    s = (raw or "").strip()
    low = s.lower().replace("_", " ")
    if not s or low in _NOISE_TOKENS or len(low) < MIN_TOKEN_LEN:
        return None
    if _HANDLE_RE.match(s.lower()):
        return None
    nkey = org_match_key(low)
    if not nkey or len(nkey) < MIN_TOKEN_LEN or nkey in _NOISE_TOKENS or nkey in blocked_keys:
        return None
    return nkey, low


def _clean_product_name(raw: str) -> tuple[str, str] | None:
    s = (raw or "").strip()
    low = s.lower().replace("_", " ")
    if not s or low in _NOISE_TOKENS or len(low) < MIN_TOKEN_LEN:
        return None
    nkey = org_match_key(low)
    if not nkey or len(nkey) < MIN_TOKEN_LEN or nkey in _NOISE_TOKENS:
        return None
    return nkey, low


def build_nvd_bundle(
    cache_data: dict[str, Any],
    *,
    now_iso: str | None = None,
) -> NvdBundle:
    """``nvd_cache.json`` 辞書から統一 ID 体系のベンダ・製品バンドルを構築する。"""
    ts = now_iso or datetime.now(UTC).isoformat()
    blocked_keys = _non_vendor_non_actors()

    vendor_cves: Counter[str] = Counter()
    vendor_raw_names: dict[str, set[str]] = {}
    prod_cves: Counter[tuple[str, str]] = Counter()
    prod_raw_names: dict[tuple[str, str], set[str]] = {}

    for _cve_id, entry in cache_data.items():
        if not isinstance(entry, dict):
            continue
        raw_vendors = entry.get("vendors") or []
        raw_products = entry.get("products") or []
        if not isinstance(raw_vendors, list):
            continue
        v_keys: list[str] = []
        for rv in raw_vendors:
            cleaned = _clean_vendor_name(str(rv), blocked_keys=blocked_keys)
            if cleaned is None:
                continue
            vkey, vdisp = cleaned
            v_keys.append(vkey)
            vendor_cves[vkey] += 1
            vendor_raw_names.setdefault(vkey, set()).add(vdisp)

        if not v_keys or not isinstance(raw_products, list):
            continue
        # 1 CVE に複数ベンダがある場合は製品所属が曖昧なので 1 ベンダのときのみ product_of 紐付け
        if len(set(v_keys)) == 1:
            sole_v = v_keys[0]
            for rp in raw_products:
                cp = _clean_product_name(str(rp))
                if cp is None:
                    continue
                pkey, pdisp = cp
                prod_cves[(sole_v, pkey)] += 1
                prod_raw_names.setdefault((sole_v, pkey), set()).add(pdisp)

    entities: list[dict[str, Any]] = []
    aliases: list[tuple[str, str, str, str, str, int]] = []
    relations: list[tuple[str, str, str, str, str]] = []

    for vkey in sorted(vendor_cves):
        eid = f"vendor:{vkey}"
        displays = sorted(vendor_raw_names[vkey], key=lambda x: (-len(x), x))
        canonical = displays[0]
        entities.append(
            {
                "entity_id": eid,
                "cluster_id": eid,
                "entity_kind": "vendor",
                "canonical_name": canonical,
                "canonical_name_ja": None,
                "canonical_name_en": canonical,
                "country_iso": None,
                "sector_canonical": "technology",
                "nta_corp_number": None,
                "hq_lat": None,
                "hq_lon": None,
                "cve_count": int(vendor_cves[vkey]),
                "source": "nvd_cpe",
                "source_priority": NVD_PRIORITY,
                "external_ref": vkey,
                "updated_at": ts,
            }
        )
        for disp in sorted(vendor_raw_names[vkey]):
            aliases.append((vkey, eid, disp, "canonical", "en", NVD_PRIORITY))

    for vkey, pkey in sorted(prod_cves):
        pid = f"prod:{vkey}:{pkey}"
        vid = f"vendor:{vkey}"
        displays = sorted(prod_raw_names[(vkey, pkey)], key=lambda x: (-len(x), x))
        canonical = displays[0]
        entities.append(
            {
                "entity_id": pid,
                "cluster_id": pid,
                "entity_kind": "product",
                "canonical_name": canonical,
                "canonical_name_ja": None,
                "canonical_name_en": canonical,
                "country_iso": None,
                "sector_canonical": None,
                "nta_corp_number": None,
                "hq_lat": None,
                "hq_lon": None,
                "cve_count": int(prod_cves[(vkey, pkey)]),
                "source": "nvd_cpe",
                "source_priority": NVD_PRIORITY,
                "external_ref": f"{vkey}:{pkey}",
                "updated_at": ts,
            }
        )
        seen_pkeys: set[tuple[str, str]] = set()
        for disp in sorted(prod_raw_names[(vkey, pkey)]):
            aliases.append((pkey, pid, disp, "canonical", "en", NVD_PRIORITY))
            seen_pkeys.add((pkey, disp))
        # ベンダー名 + 製品名 ("Ivanti Connect Secure" 等) での直接解決用別名を追加
        v_disp = sorted(vendor_raw_names[vkey], key=lambda x: (-len(x), x))[0]
        combined_raw = f"{v_disp} {canonical}"
        combined_key = org_match_key(combined_raw)
        if combined_key and (combined_key, combined_raw) not in seen_pkeys:
            aliases.append((combined_key, pid, combined_raw, "canonical", "en", NVD_PRIORITY))
        relations.append((pid, "product_of", vid, "nvd_cpe", ts))

    return NvdBundle(
        entities=tuple(entities),
        aliases=tuple(aliases),
        relations=tuple(relations),
        vendor_count=len(vendor_cves),
        product_count=len(prod_cves),
    )


def apply_nvd_rows(
    con: Any,
    bundle: NvdBundle,
    *,
    version_tag: str,
    now_iso: str | None = None,
) -> dict[str, int]:
    """NVD バンドルを `kb_*` へ投入する。既存 `cluster_id` (same_as 統合済) を保持 (C-A)。"""
    ts = now_iso or datetime.now(UTC).isoformat()
    existing_clusters: dict[str, str] = {}
    for row in con.execute(
        "SELECT entity_id, cluster_id FROM kb_entities WHERE source = 'nvd_cpe'"
    ).fetchall():
        eid = str(row[0] if not hasattr(row, "keys") else row["entity_id"])
        cid = str(row[1] if not hasattr(row, "keys") else row["cluster_id"])
        existing_clusters[eid] = cid

    con.execute(
        "DELETE FROM kb_aliases WHERE entity_id IN "
        "(SELECT entity_id FROM kb_entities WHERE source = 'nvd_cpe')"
    )
    con.execute("DELETE FROM kb_relations WHERE source = 'nvd_cpe' AND rel_type != 'same_as'")
    con.execute("DELETE FROM kb_entities WHERE source = 'nvd_cpe'")

    con.executemany(
        "INSERT INTO kb_entities "
        "(entity_id, cluster_id, entity_kind, canonical_name, canonical_name_ja, "
        "canonical_name_en, country_iso, sector_canonical, nta_corp_number, "
        "hq_lat, hq_lon, cve_count, source, source_priority, external_ref, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                e["entity_id"],
                existing_clusters.get(e["entity_id"], e["cluster_id"]),
                e["entity_kind"],
                e["canonical_name"],
                e["canonical_name_ja"],
                e["canonical_name_en"],
                e["country_iso"],
                e["sector_canonical"],
                e["nta_corp_number"],
                e["hq_lat"],
                e["hq_lon"],
                e["cve_count"],
                e["source"],
                e["source_priority"],
                e["external_ref"],
                e["updated_at"],
            )
            for e in bundle.entities
        ],
    )
    con.executemany(
        "INSERT INTO kb_aliases "
        "(norm_key, entity_id, alias_raw, alias_kind, lang, source_priority) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        list(bundle.aliases),
    )
    con.executemany(
        "INSERT INTO kb_relations "
        "(src_entity_id, rel_type, dst_entity_id, source, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        list(bundle.relations),
    )
    group_counts = {
        "vendors": bundle.vendor_count,
        "products": bundle.product_count,
    }
    con.execute(
        "INSERT INTO kb_meta "
        "(source, version_tag, norm_version, row_count, group_counts_json, "
        "ingested_at, license, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (source) DO UPDATE SET "
        "version_tag=excluded.version_tag, norm_version=excluded.norm_version, "
        "row_count=excluded.row_count, group_counts_json=excluded.group_counts_json, "
        "ingested_at=excluded.ingested_at, license=excluded.license, notes=excluded.notes",
        (
            "nvd_cpe",
            version_tag,
            NORM_VERSION,
            len(bundle.entities),
            json.dumps(group_counts, sort_keys=True),
            ts,
            NVD_LICENSE,
            "local nvd_cache.json ingest",
        ),
    )
    con.commit()
    return {
        "vendors": bundle.vendor_count,
        "products": bundle.product_count,
        "aliases": len(bundle.aliases),
        "relations": len(bundle.relations),
    }


def sync_nvd_kb_safely(
    *,
    dry_run: bool = False,
    cache_path: Path = DEFAULT_NVD_CACHE_PATH,
    con: Any | None = None,
) -> dict[str, int] | None:
    """``mitre-actor-sync`` 末尾から独立実行される軽量 NVD KB 同期 (M-c)。

    例外はすべて捕捉してログに残し、呼び出し元のジョブを失敗させない。
    """
    if dry_run or not cache_path.exists():
        return None
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        bundle = build_nvd_bundle(raw)
        version_tag = datetime.now(UTC).strftime("%Y%m%d")
        db_con: Any | None = None
        try:
            if con is None:
                from src.storage.db_backend import connect
                from src.storage.kb_schema import ensure_kb_schema

                db_con = connect()
                dialect = (
                    "postgres"
                    if hasattr(db_con, "_conn") or "Pg" in type(db_con).__name__
                    else "sqlite"
                )
                ensure_kb_schema(db_con, dialect=dialect)
                target_con = db_con
            else:
                target_con = con
            stats = apply_nvd_rows(target_con, bundle, version_tag=version_tag)
            # C-A: NVD 更新後にソース横断クラスタを再統合し、変更があれば snapshot_id を更新
            from src.kb.reconcile import reconcile_clusters_in_conn
            from src.kb.snapshot import create_kb_snapshot

            rec = reconcile_clusters_in_conn(target_con, apply=True)
            stats["unreconciled_collisions"] = len(rec.unreconciled_collisions)
            if rec.unreconciled_collisions:
                _log.warning(
                    "kb_nvd_unreconciled_collisions",
                    count=len(rec.unreconciled_collisions),
                )
            create_kb_snapshot(target_con, write_archive=False)
        finally:
            if db_con is not None:
                db_con.close()
        _log.info("kb_nvd_sync_ok", **stats)
        return stats
    except Exception as e:  # noqa: BLE001 — M-c: NVD 同期失敗で mitre-actor-sync を落とさない
        _log.warning("kb_nvd_sync_failed", error=str(e))
        return None
