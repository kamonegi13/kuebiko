"""ローカル KB 3 層読取ストア (Tier A メモリ専用 + Tier B PG/SQLite + SnapshotKBStore、KB-1-05)。

設計契約:
- H11 / M-b: Tier B は独立した短命読取接続で ``to_regclass`` / ``sqlite_master`` と
  ``kb_meta.norm_version == NORM_VERSION`` を 60 秒 TTL で検査し、不在/不一致時は SQL を投げず
  フェイルオープン (呼び出し元トランザクション非汚染・DDL 適用後 60 秒以内に自動復帰)。
- H12 / M-a: ``config/local/kb_overrides.yaml`` はインメモリ専用 (``READ_ONLY=1`` や
  ``allow_local_overrides=False`` では読まない、PG に書かない)。
- M4: PG/SQLite 完全互換のため ``COLLATE "C"`` は使わず Python 側で ASCII 昇順ソートする。
"""

from __future__ import annotations

import contextlib
import gzip
import json
import sqlite3
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, cast

import yaml

from src.cti.ci_operator_roster import SYSTEMIC_NODE_IDS, OperatorDef, load_operators
from src.cti.vendors_vocab import load_vendors_vocab
from src.kb.models import EntityKind, KBEntityRecord
from src.kb.normalize import NORM_VERSION, extract_host_and_reg_domain, org_match_key
from src.logging_config import get_logger

_log = get_logger(__name__)

DEFAULT_CURATED_LINKS_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "cti" / "kb_curated_links.yaml"
)
DEFAULT_LOCAL_OVERRIDES_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "local" / "kb_overrides.yaml"
)

_NISC_TO_CANONICAL_SECTOR: dict[str, str] = {
    "electricity": "energy",
    "gas": "energy",
    "oil": "energy",
    "water": "critical_infra",
    "it_telecom": "telecom",
    "finance": "financial",
    "credit": "financial",
    "railway": "critical_infra",
    "aviation": "critical_infra",
    "airport": "critical_infra",
    "logistics": "critical_infra",
    "port": "critical_infra",
    "medical": "healthcare",
    "chemical": "manufacturing",
    "government": "government",
    "defense": "defense",
}


def _row_get(row: Any, idx: int, key: str) -> Any:
    return row[key] if hasattr(row, "keys") else row[idx]


def _load_curated_links(path: Path) -> dict[str, str]:
    """``kb_curated_links.yaml`` から src_entity_id → dst_entity_id マップを読む。"""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    links = raw.get("links") if isinstance(raw, dict) else []
    out: dict[str, str] = {}
    for item in links or []:
        if isinstance(item, dict) and item.get("src") and item.get("dst"):
            out[str(item["src"]).strip()] = str(item["dst"]).strip()
    return out


def _load_local_overrides(path: Path) -> list[KBEntityRecord]:
    """運用者固有上書き (gitignore, インメモリ専用、H12) を読む。不在時は空。"""
    if not path.exists():
        return []
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        _log.warning("kb_local_overrides_unreadable", error=str(e))
        return []
    entries = raw.get("entities") if isinstance(raw, dict) else []
    out: list[KBEntityRecord] = []
    for item in entries or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("id") or "").strip()
        canon = str(item.get("canonical_name") or "").strip()
        if not key or not canon:
            continue
        eid = key if key.startswith("local:") else f"local:{key}"
        ekind = str(item.get("entity_kind") or "organization").strip()
        if ekind not in ("organization", "government", "vendor", "product"):
            ekind = "organization"
        hosts: list[str] = []
        regs: list[str] = []
        for raw_dom in item.get("domains") or []:
            parsed = extract_host_and_reg_domain(str(raw_dom))
            if parsed is not None and not parsed[2]:
                hosts.append(parsed[0])
                regs.append(parsed[1])
        aliases = tuple(
            dict.fromkeys([canon, *(str(a).strip() for a in (item.get("aliases") or []) if a)])
        )
        out.append(
            KBEntityRecord(
                entity_id=eid,
                cluster_id=str(item.get("cluster_id") or eid),
                entity_kind=cast(EntityKind, ekind),
                canonical_name=canon,
                canonical_name_ja=item.get("canonical_name_ja"),
                canonical_name_en=item.get("canonical_name_en"),
                country_iso=str(item["country_iso"]).upper() if item.get("country_iso") else None,
                sector_canonical=item.get("sector_canonical"),
                source="local_override",
                source_priority=10,
                website_hosts=tuple(dict.fromkeys(hosts)),
                website_reg_domains=tuple(dict.fromkeys(regs)),
                aliases=aliases,
            )
        )
    return out


class KBStore:
    """Tier A (メモリ専用 60s TTL) + Tier B (PG/SQLite 独立短命接続・60s TTL 自動復帰)。"""

    def __init__(
        self,
        *,
        db_connector: Callable[[], Any] | None = None,
        shared_con: Any | None = None,
        dialect: Literal["postgres", "sqlite"] = "sqlite",
        allow_local_overrides: bool = True,
        curated_links_path: Path = DEFAULT_CURATED_LINKS_PATH,
        local_overrides_path: Path = DEFAULT_LOCAL_OVERRIDES_PATH,
        ttl_seconds: float = 60.0,
        operators_loader: Callable[[], tuple[OperatorDef, ...]] | None = None,
    ) -> None:
        self._db_connector = db_connector
        self._shared_con = shared_con
        self._dialect = dialect
        self._allow_local = allow_local_overrides
        self._links_path = curated_links_path
        self._local_path = local_overrides_path
        self._ttl = ttl_seconds
        self._operators_loader = operators_loader or load_operators
        self._lock = threading.Lock()

        self._tier_a_ts: float = 0.0
        self._tier_a_by_key: dict[str, list[tuple[KBEntityRecord, str]]] = {}
        self._tier_a_by_cluster: dict[str, list[KBEntityRecord]] = {}
        self._tier_a_by_host: dict[str, list[KBEntityRecord]] = {}
        self._tier_a_by_reg: dict[str, list[KBEntityRecord]] = {}
        self._curated_links: dict[str, str] = {}

        self._tier_b_ts: float = 0.0
        self._tier_b_available: bool = False
        self._latest_snapshot_id: str = ""

    @property
    def tier_b_available(self) -> bool:
        with self._lock:
            self._refresh_tier_b_status_locked()
            return self._tier_b_available

    @property
    def snapshot_id(self) -> str:
        with self._lock:
            self._refresh_tier_b_status_locked()
            return self._latest_snapshot_id

    @contextlib.contextmanager
    def _open_read_con(self) -> Any:
        if self._shared_con is not None:
            yield self._shared_con
            return
        if self._db_connector is None:
            yield None
            return
        con = self._db_connector()
        try:
            yield con
        finally:
            with contextlib.suppress(Exception):
                con.close()

    def _refresh_tier_a_locked(self) -> None:
        now = time.monotonic()
        if self._tier_a_ts > 0.0 and (now - self._tier_a_ts) < self._ttl:
            return
        self._tier_a_ts = now
        links = _load_curated_links(self._links_path)
        self._curated_links = links

        records: list[KBEntityRecord] = []
        if self._allow_local:
            records.extend(_load_local_overrides(self._local_path))

        # Tier A2: jp_ci_operators (is_critical_infra の唯一の権威)
        for op in self._operators_loader():
            eid = f"ci:{op.id}"
            cid = links.get(eid, eid)
            aliases = tuple(dict.fromkeys([op.canonical, *op.aliases]))
            records.append(
                KBEntityRecord(
                    entity_id=eid,
                    cluster_id=cid,
                    entity_kind="organization",
                    canonical_name=op.canonical,
                    canonical_name_ja=op.canonical,
                    country_iso="JP",
                    sector_canonical=_NISC_TO_CANONICAL_SECTOR.get(op.sector, "critical_infra"),
                    nisc_sector=op.sector,
                    is_critical_infra=True,
                    is_systemic_node=op.id in SYSTEMIC_NODE_IDS,
                    source="jp_ci_roster",
                    source_priority=20,
                    aliases=aliases,
                )
            )

        # Tier A3: curated vendors (vendors.yaml の vendors 区分のみ、non_actor_orgs 除外)
        for vname in sorted(load_vendors_vocab().vendors):
            nkey = org_match_key(vname)
            if not nkey:
                continue
            eid = f"vendor:{nkey}"
            cid = links.get(eid, eid)
            records.append(
                KBEntityRecord(
                    entity_id=eid,
                    cluster_id=cid,
                    entity_kind="vendor",
                    canonical_name=vname,
                    canonical_name_en=vname,
                    sector_canonical="technology",
                    source="curated_vendor",
                    source_priority=30,
                    aliases=(vname,),
                )
            )

        by_key: dict[str, list[tuple[KBEntityRecord, str]]] = {}
        by_cluster: dict[str, list[KBEntityRecord]] = {}
        by_host: dict[str, list[KBEntityRecord]] = {}
        by_reg: dict[str, list[KBEntityRecord]] = {}
        for rec in records:
            by_cluster.setdefault(rec.cluster_id, []).append(rec)
            for alias in rec.aliases:
                akey = org_match_key(alias)
                if akey:
                    by_key.setdefault(akey, []).append((rec, alias))
            for h in rec.website_hosts:
                by_host.setdefault(h, []).append(rec)
            for rd in rec.website_reg_domains:
                by_reg.setdefault(rd, []).append(rec)

        self._tier_a_by_key = by_key
        self._tier_a_by_cluster = by_cluster
        self._tier_a_by_host = by_host
        self._tier_a_by_reg = by_reg

    def _refresh_tier_b_status_locked(self) -> None:
        now = time.monotonic()
        if self._tier_b_ts > 0.0 and (now - self._tier_b_ts) < self._ttl:
            return
        self._tier_b_ts = now
        if self._shared_con is None and self._db_connector is None:
            self._tier_b_available = False
            return
        try:
            with self._open_read_con() as con:
                if con is None:
                    self._tier_b_available = False
                    return
                if self._dialect == "postgres":
                    chk = con.execute("SELECT to_regclass('public.kb_entities')").fetchone()
                    if chk is None or _row_get(chk, 0, "to_regclass") is None:
                        self._tier_b_available = False
                        return
                else:
                    chk = con.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name='kb_entities'"
                    ).fetchone()
                    if chk is None:
                        self._tier_b_available = False
                        return
                meta_rows = con.execute("SELECT source, norm_version FROM kb_meta").fetchall()
                for mr in meta_rows:
                    nv = str(_row_get(mr, 1, "norm_version") or "")
                    if nv and nv != NORM_VERSION:
                        _log.warning(
                            "kb_tier_b_norm_mismatch",
                            source=str(_row_get(mr, 0, "source")),
                            db_norm=nv,
                            code_norm=NORM_VERSION,
                        )
                        self._tier_b_available = False
                        return
                snap = con.execute(
                    "SELECT snapshot_id FROM kb_snapshots ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
                self._latest_snapshot_id = (
                    str(_row_get(snap, 0, "snapshot_id")) if snap is not None else ""
                )
                self._tier_b_available = True
        except Exception as e:  # noqa: BLE001 — H11: 表不在・接続不能は安全に fail-open
            _log.debug("kb_tier_b_check_failed", error=str(e))
            self._tier_b_available = False

    def lookup_by_norm_key(
        self,
        norm_key: str,
        *,
        allowed_kinds: frozenset[EntityKind],
        allow_local_override: bool = True,
    ) -> list[tuple[KBEntityRecord, str]]:
        """Tier A + Tier B を同一 ``norm_key`` で並列照合し、Python 側決定的昇順で返す (M4)。"""
        with self._lock:
            self._refresh_tier_a_locked()
            self._refresh_tier_b_status_locked()
            out: list[tuple[KBEntityRecord, str]] = [
                (rec, raw)
                for rec, raw in self._tier_a_by_key.get(norm_key, ())
                if rec.entity_kind in allowed_kinds
                and (allow_local_override or rec.source != "local_override")
            ]
            tier_b_ok = self._tier_b_available
            links = dict(self._curated_links)

        if tier_b_ok:
            b_rows = self._query_tier_b_by_norm_key(norm_key, allowed_kinds, links)
            out.extend(b_rows)
        # Python 側 ASCII コードポイント昇順 (PG/SQLite 完全互換、M4)
        out.sort(key=lambda item: (item[0].source_priority, item[0].entity_id, item[1]))
        return out

    def fetch_cluster_records(
        self,
        cluster_id: str,
        *,
        allow_local_override: bool = True,
    ) -> list[KBEntityRecord]:
        """同一 ``cluster_id`` に属する全 Tier A + Tier B 行を集めて返す (per-field merge 用)。"""
        with self._lock:
            self._refresh_tier_a_locked()
            self._refresh_tier_b_status_locked()
            recs = [
                r
                for r in self._tier_a_by_cluster.get(cluster_id, ())
                if allow_local_override or r.source != "local_override"
            ]
            tier_b_ok = self._tier_b_available
        if tier_b_ok:
            recs.extend(self._query_tier_b_by_cluster(cluster_id))
        recs.sort(key=lambda r: (r.source_priority, r.entity_id))
        return recs

    def lookup_by_domain(
        self,
        full_host: str,
        reg_domain: str,
        *,
        full_host_only: bool,
        allow_local_override: bool = True,
    ) -> list[KBEntityRecord]:
        """公式ドメイン (非共有ホスト) からエンティティ候補を引く (H6)。"""
        with self._lock:
            self._refresh_tier_a_locked()
            self._refresh_tier_b_status_locked()
            out: list[KBEntityRecord] = []
            seen_ids: set[str] = set()
            for r in self._tier_a_by_host.get(full_host, ()):
                if (
                    allow_local_override or r.source != "local_override"
                ) and r.entity_id not in seen_ids:
                    seen_ids.add(r.entity_id)
                    out.append(r)
            if not full_host_only:
                for r in self._tier_a_by_reg.get(reg_domain, ()):
                    if (
                        allow_local_override or r.source != "local_override"
                    ) and r.entity_id not in seen_ids:
                        seen_ids.add(r.entity_id)
                        out.append(r)
            tier_b_ok = self._tier_b_available
        if tier_b_ok:
            for r in self._query_tier_b_by_domain(full_host, reg_domain, full_host_only):
                if r.entity_id not in seen_ids:
                    seen_ids.add(r.entity_id)
                    out.append(r)
        out.sort(key=lambda r: (r.source_priority, r.entity_id))
        return out

    def find_relation(
        self,
        cluster_a: str,
        cluster_b: str,
        rel_types: frozenset[str],
    ) -> str | None:
        """2 クラスタ間の直接 1 ホップ関係 (subsidiary_of / renamed_to) を返す (C3)。"""
        with self._lock:
            self._refresh_tier_b_status_locked()
            if not self._tier_b_available:
                return None
        try:
            with self._open_read_con() as con:
                if con is None:
                    return None
                rows = con.execute(
                    "SELECT r.rel_type FROM kb_relations r "
                    "JOIN kb_entities s ON s.entity_id = r.src_entity_id "
                    "JOIN kb_entities d ON d.entity_id = r.dst_entity_id "
                    "WHERE ((s.cluster_id = ? AND d.cluster_id = ?) "
                    "   OR (s.cluster_id = ? AND d.cluster_id = ?))",
                    (cluster_a, cluster_b, cluster_b, cluster_a),
                ).fetchall()
        except Exception:  # noqa: BLE001
            return None
        for row in rows:
            rt = str(_row_get(row, 0, "rel_type"))
            if rt in rel_types:
                return rt
        return None

    def query_geo_place(
        self,
        table: Literal["geo_cities", "geo_admin1"],
        name_lower: str,
        country_iso: str | None = None,
    ) -> list[tuple[str, float, float, int]]:
        """``geo_cities`` / ``geo_admin1`` から ``(country_code, lat, lon, population)`` を引く。"""
        if table not in ("geo_cities", "geo_admin1"):
            return []
        try:
            with self._open_read_con() as con:
                if con is None:
                    return []
                if country_iso:
                    rows = con.execute(
                        f"SELECT country_code, lat, lon, population FROM {table} "  # noqa: S608
                        "WHERE name_lower = ? AND country_code = ? ORDER BY population DESC",
                        (name_lower, country_iso.upper()),
                    ).fetchall()
                else:
                    rows = con.execute(
                        f"SELECT country_code, lat, lon, population FROM {table} "  # noqa: S608
                        "WHERE name_lower = ? ORDER BY population DESC",
                        (name_lower,),
                    ).fetchall()
        except Exception:  # noqa: BLE001
            return []
        return [
            (
                str(_row_get(r, 0, "country_code")).upper(),
                float(_row_get(r, 1, "lat")),
                float(_row_get(r, 2, "lon")),
                int(_row_get(r, 3, "population") or 0),
            )
            for r in rows
        ]

    def _hydrate_tier_b_entities(self, con: Any, rows: list[Any]) -> list[KBEntityRecord]:
        if not rows:
            return []
        eids = [str(_row_get(r, 0, "entity_id")) for r in rows]
        ph = ",".join("?" for _ in eids)
        aliases_map: dict[str, list[str]] = {}
        for ar in con.execute(
            f"SELECT entity_id, alias_raw FROM kb_aliases WHERE entity_id IN ({ph})",  # noqa: S608
            eids,
        ).fetchall():
            aliases_map.setdefault(str(_row_get(ar, 0, "entity_id")), []).append(
                str(_row_get(ar, 1, "alias_raw"))
            )
        hosts_map: dict[str, list[str]] = {}
        regs_map: dict[str, list[str]] = {}
        for dr in con.execute(
            f"SELECT entity_id, full_host, reg_domain FROM kb_entity_domains "  # noqa: S608
            f"WHERE is_shared_host = 0 AND entity_id IN ({ph})",
            eids,
        ).fetchall():
            deid = str(_row_get(dr, 0, "entity_id"))
            hosts_map.setdefault(deid, []).append(str(_row_get(dr, 1, "full_host")))
            regs_map.setdefault(deid, []).append(str(_row_get(dr, 2, "reg_domain")))

        out: list[KBEntityRecord] = []
        for r in rows:
            eid = str(_row_get(r, 0, "entity_id"))
            cid = str(_row_get(r, 1, "cluster_id"))
            ekind = cast(EntityKind, str(_row_get(r, 2, "entity_kind")))
            cname = str(_row_get(r, 3, "canonical_name"))
            aliases = tuple(sorted(set(aliases_map.get(eid, [cname]))))
            out.append(
                KBEntityRecord(
                    entity_id=eid,
                    cluster_id=cid,
                    entity_kind=ekind,
                    canonical_name=cname,
                    canonical_name_ja=_row_get(r, 4, "canonical_name_ja"),
                    canonical_name_en=_row_get(r, 5, "canonical_name_en"),
                    country_iso=_row_get(r, 6, "country_iso"),
                    sector_canonical=_row_get(r, 7, "sector_canonical"),
                    nta_corp_number=_row_get(r, 8, "nta_corp_number"),
                    hq_lat=_row_get(r, 9, "hq_lat"),
                    hq_lon=_row_get(r, 10, "hq_lon"),
                    cve_count=int(_row_get(r, 11, "cve_count") or 0),
                    source=str(_row_get(r, 12, "source")),
                    source_priority=int(_row_get(r, 13, "source_priority")),
                    website_hosts=tuple(sorted(set(hosts_map.get(eid, ())))),
                    website_reg_domains=tuple(sorted(set(regs_map.get(eid, ())))),
                    aliases=aliases,
                )
            )
        return out

    def _query_tier_b_by_norm_key(
        self,
        norm_key: str,
        allowed_kinds: frozenset[EntityKind],
        links: dict[str, str],
    ) -> list[tuple[KBEntityRecord, str]]:
        try:
            with self._open_read_con() as con:
                if con is None:
                    return []
                rows = con.execute(
                    "SELECT e.entity_id, e.cluster_id, e.entity_kind, e.canonical_name, "
                    "e.canonical_name_ja, e.canonical_name_en, e.country_iso, e.sector_canonical, "
                    "e.nta_corp_number, e.hq_lat, e.hq_lon, e.cve_count, e.source, "
                    "e.source_priority, a.alias_raw "
                    "FROM kb_aliases a JOIN kb_entities e ON e.entity_id = a.entity_id "
                    "WHERE a.norm_key = ?",
                    (norm_key,),
                ).fetchall()
                filtered = [r for r in rows if str(_row_get(r, 2, "entity_kind")) in allowed_kinds]
                hydrated = {r.entity_id: r for r in self._hydrate_tier_b_entities(con, filtered)}
        except Exception:  # noqa: BLE001
            return []
        out: list[tuple[KBEntityRecord, str]] = []
        for r in filtered:
            eid = str(_row_get(r, 0, "entity_id"))
            alias_raw = str(_row_get(r, 14, "alias_raw"))
            rec = hydrated.get(eid)
            if rec is None:
                continue
            if eid in links and rec.cluster_id != links[eid]:
                rec = KBEntityRecord(**{**rec.__dict__, "cluster_id": links[eid]})
            out.append((rec, alias_raw))
        return out

    def _query_tier_b_by_cluster(self, cluster_id: str) -> list[KBEntityRecord]:
        try:
            with self._open_read_con() as con:
                if con is None:
                    return []
                rows = con.execute(
                    "SELECT entity_id, cluster_id, entity_kind, canonical_name, "
                    "canonical_name_ja, canonical_name_en, country_iso, sector_canonical, "
                    "nta_corp_number, hq_lat, hq_lon, cve_count, source, source_priority "
                    "FROM kb_entities WHERE cluster_id = ?",
                    (cluster_id,),
                ).fetchall()
                return self._hydrate_tier_b_entities(con, rows)
        except Exception:  # noqa: BLE001
            return []

    def _query_tier_b_by_domain(
        self, full_host: str, reg_domain: str, full_host_only: bool
    ) -> list[KBEntityRecord]:
        try:
            with self._open_read_con() as con:
                if con is None:
                    return []
                if full_host_only:
                    sql = (
                        "SELECT DISTINCT e.entity_id, e.cluster_id, e.entity_kind, "
                        "e.canonical_name, e.canonical_name_ja, e.canonical_name_en, "
                        "e.country_iso, e.sector_canonical, e.nta_corp_number, e.hq_lat, "
                        "e.hq_lon, e.cve_count, e.source, e.source_priority "
                        "FROM kb_entity_domains d JOIN kb_entities e ON e.entity_id = d.entity_id "
                        "WHERE d.is_shared_host = 0 AND d.full_host = ?"
                    )
                    rows = con.execute(sql, (full_host,)).fetchall()
                else:
                    sql = (
                        "SELECT DISTINCT e.entity_id, e.cluster_id, e.entity_kind, "
                        "e.canonical_name, e.canonical_name_ja, e.canonical_name_en, "
                        "e.country_iso, e.sector_canonical, e.nta_corp_number, e.hq_lat, "
                        "e.hq_lon, e.cve_count, e.source, e.source_priority "
                        "FROM kb_entity_domains d JOIN kb_entities e ON e.entity_id = d.entity_id "
                        "WHERE d.is_shared_host = 0 AND (d.full_host = ? OR d.reg_domain = ?)"
                    )
                    rows = con.execute(sql, (full_host, reg_domain)).fetchall()
                return self._hydrate_tier_b_entities(con, rows)
        except Exception:  # noqa: BLE001
            return []


def _open_snapshot_sqlite(path: Path) -> sqlite3.Connection:
    """凍結スナップショット SQLite を開く。閉鎖責任は SnapshotKBStore.close()。"""
    con = sqlite3.connect(str(path), check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


class SnapshotKBStore(KBStore):
    """凍結アーカイブ (.sqlite.gz) から 100% 再現可能にロードする再生/SFT 専用ストア (H-E)。"""

    def __init__(self, archive_path: Path) -> None:
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp_f:
            self._tmp_path = Path(tmp_f.name)
        with gzip.open(archive_path, "rb") as src, self._tmp_path.open("wb") as dst:
            while chunk := src.read(1 << 20):
                dst.write(chunk)
        opened = _open_snapshot_sqlite(self._tmp_path)
        frozen_ops = self._read_frozen_operators(opened)
        super().__init__(
            shared_con=opened,
            dialect="sqlite",
            allow_local_overrides=False,  # 凍結再生・SFT は私的上書きを絶対に含めない
            operators_loader=lambda: frozen_ops,
        )

    @staticmethod
    def _read_frozen_operators(con: sqlite3.Connection) -> tuple[OperatorDef, ...]:
        try:
            row = con.execute(
                "SELECT value FROM snapshot_tier_a WHERE key = 'jp_ci_operators'"
            ).fetchone()
            if row is None:
                return ()
            items = json.loads(str(row[0]))
            return tuple(
                OperatorDef(
                    id=str(x["id"]),
                    canonical=str(x["canonical"]),
                    aliases=tuple(x.get("aliases") or ()),
                    sector=str(x["sector"]),
                )
                for x in items
            )
        except sqlite3.Error:
            return ()

    def close(self) -> None:
        if self._shared_con is not None:
            with contextlib.suppress(Exception):
                self._shared_con.close()
            self._shared_con = None
        with contextlib.suppress(OSError):
            self._tmp_path.unlink()
