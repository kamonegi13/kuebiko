"""Wikidata 一次データの設定読込・QID ライブ検証・多値属性規則・PG/SQLite 投入 (KB-1-02)。

設計契約 (03 §3.2〜3.4):
- C1: すべての登録 QID のライブ英語ラベル (``rdfs:label`` lang='en') を検証し、1 件でも
  不一致なら即座に ValueError で中断する。
- H5: P17 (終了除外・2 国以上は NULL) / P452 (2 業種以上は NULL) / P749 (終了・政府階層除外) /
  P856 (共有ホスト除外・複数ドメイン許容) / P1366 (解散済かつ 1 件一意のみ)。
- M1: 型グループ別の最小絶対件数 (初回) + 前回 ``group_counts_json`` 比 90% 下限 (2 回目以降)。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from src.kb.normalize import NORM_VERSION, extract_host_and_reg_domain, org_match_key

DEFAULT_SECTOR_MAP_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "cti" / "kb_wikidata_sector_map.yaml"
)
DEFAULT_COUNTRIES_PATH = Path(__file__).resolve().parents[2] / "config" / "cti" / "countries.yaml"
WIKIDATA_PRIORITY = 40
WIKIDATA_LICENSE = "CC0-1.0"
MIN_RETENTION_RATIO = 0.90

_QID_RE = re.compile(r"(Q\d+)$")


@dataclass(frozen=True)
class EntityTypeSpec:
    qid: str
    expected_label_en: str
    entity_kind: str
    canonical: str | None
    min_rows: int


@dataclass(frozen=True)
class IndustrySpec:
    qid: str
    expected_label_en: str
    canonical: str | None


@dataclass(frozen=True)
class WikidataSectorMap:
    entity_types: tuple[EntityTypeSpec, ...]
    industry_map: dict[str, IndustrySpec]

    def all_expected_labels(self) -> dict[str, str]:
        out = {t.qid: t.expected_label_en for t in self.entity_types}
        for qid, spec in self.industry_map.items():
            out[qid] = spec.expected_label_en
        return out


@dataclass(frozen=True)
class WikidataBundle:
    """分割 WDQS クエリからローカル結合した投入レコード群。"""

    entities: tuple[dict[str, Any], ...]
    aliases: tuple[tuple[str, str, str, str, str, int], ...]
    domains: tuple[tuple[str, str, str, int, str], ...]
    relations: tuple[tuple[str, str, str, str, str], ...]
    group_counts: dict[str, int]


def extract_qid(uri_or_qid: str) -> str | None:
    m = _QID_RE.search((uri_or_qid or "").strip())
    return m.group(1) if m else None


def load_sector_map(path: Path = DEFAULT_SECTOR_MAP_PATH) -> WikidataSectorMap:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    etypes = tuple(
        EntityTypeSpec(
            qid=str(r["qid"]).strip(),
            expected_label_en=str(r["expected_label_en"]).strip(),
            entity_kind=str(r["entity_kind"]).strip(),
            canonical=str(r["canonical"]).strip() if r.get("canonical") else None,
            min_rows=int(r.get("min_rows", 0)),
        )
        for r in raw.get("entity_types") or []
    )
    imap = {
        str(r["qid"]).strip(): IndustrySpec(
            qid=str(r["qid"]).strip(),
            expected_label_en=str(r["expected_label_en"]).strip(),
            canonical=str(r["canonical"]).strip() if r.get("canonical") else None,
        )
        for r in raw.get("industry_map") or []
    }
    return WikidataSectorMap(entity_types=etypes, industry_map=imap)


def load_valid_country_isos(path: Path = DEFAULT_COUNTRIES_PATH) -> frozenset[str]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    canon = raw.get("canonical") if isinstance(raw, dict) else {}
    return frozenset(str(k).strip().upper() for k in (canon or {}))


def assert_live_qid_labels(
    expected: dict[str, str],
    actual: dict[str, str],
) -> None:
    """C1 関門: 全登録 QID のライブ英語ラベルが expected と完全一致しなければ ValueError。"""
    mismatches: list[str] = []
    for qid, exp in sorted(expected.items()):
        got = actual.get(qid)
        if got is None:
            mismatches.append(f"{qid}: missing live label (expected {exp!r})")
        elif got.strip().lower() != exp.strip().lower():
            mismatches.append(f"{qid}: expected {exp!r}, got {got!r}")
    if mismatches:
        raise ValueError("Wikidata QID label mismatch:\n" + "\n".join(mismatches))


def check_group_count_guards(
    sector_map: WikidataSectorMap,
    new_counts: dict[str, int],
    prev_counts: dict[str, int] | None = None,
    *,
    enforce_min_rows: bool = True,
) -> None:
    """M1 関門: 型グループ別最小絶対件数 + 前回比 90% 下限を検証する。"""
    errors: list[str] = []
    for spec in sector_map.entity_types:
        got = int(new_counts.get(spec.qid, 0))
        if enforce_min_rows and spec.min_rows > 0 and got < spec.min_rows:
            errors.append(
                f"{spec.qid} ({spec.expected_label_en}): {got} < min_rows {spec.min_rows}"
            )
        if prev_counts and spec.qid in prev_counts and prev_counts[spec.qid] > 0:
            floor = int(prev_counts[spec.qid] * MIN_RETENTION_RATIO)
            if got < floor:
                prev_n = prev_counts[spec.qid]
                errors.append(f"{spec.qid} ({spec.expected_label_en}): {got} < 90% of {prev_n}")
    if errors:
        raise ValueError("Wikidata group count guard failed:\n" + "\n".join(errors))


def build_wikidata_bundle(
    *,
    sector_map: WikidataSectorMap,
    valid_isos: frozenset[str],
    base_rows: list[dict[str, Any]],
    label_rows: list[dict[str, Any]],
    country_rows: list[dict[str, Any]],
    industry_rows: list[dict[str, Any]],
    parent_rows: list[dict[str, Any]],
    website_rows: list[dict[str, Any]],
    replaced_rows: list[dict[str, Any]],
    now_iso: str | None = None,
    prune_low_signal: bool = False,
) -> WikidataBundle:
    """分割クエリ結果をローカル結合し、H5 多値規則を適用して投入バンドルを構築する。"""
    ts = now_iso or datetime.now(UTC).isoformat()
    type_by_qid = {t.qid: t for t in sector_map.entity_types}

    # 1. 基本集合 (QID ごとに型集合・座標・法人番号・解散フラグを統合)
    by_qid: dict[str, dict[str, Any]] = {}
    group_qids: dict[str, set[str]] = {t.qid: set() for t in sector_map.entity_types}
    for row in base_rows:
        qid = extract_qid(str(row.get("qid") or ""))
        tqid = extract_qid(str(row.get("type_qid") or ""))
        if not qid or not tqid or tqid not in type_by_qid:
            continue
        group_qids[tqid].add(qid)
        rec = by_qid.setdefault(
            qid,
            {
                "types": set(),
                "hq_lat": None,
                "hq_lon": None,
                "nta_corp_number": None,
                "dissolved": False,
            },
        )
        rec["types"].add(tqid)
        if rec["hq_lat"] is None and row.get("lat") is not None and row.get("lon") is not None:
            try:
                rec["hq_lat"] = float(row["lat"])
                rec["hq_lon"] = float(row["lon"])
            except (TypeError, ValueError):
                pass
        corp = str(row.get("nta_corp_number") or "").strip()
        if corp and len(corp) == 13 and corp.isdigit() and rec["nta_corp_number"] is None:
            rec["nta_corp_number"] = corp
        if row.get("dissolved"):
            rec["dissolved"] = True

    # 2. ラベル / 別名 (ja / en)
    labels_ja: dict[str, str] = {}
    labels_en: dict[str, str] = {}
    raw_aliases: dict[str, set[tuple[str, str, str]]] = {}
    for row in label_rows:
        qid = extract_qid(str(row.get("qid") or ""))
        if not qid or qid not in by_qid:
            continue
        val = str(row.get("value") or "").strip()
        lang = str(row.get("lang") or "").strip().lower()
        kind = str(row.get("kind") or "label").strip()
        if not val or lang not in ("ja", "en"):
            continue
        if kind == "label":
            if lang == "ja" and qid not in labels_ja:
                labels_ja[qid] = val
            elif lang == "en" and qid not in labels_en:
                labels_en[qid] = val
            alias_kind = f"label_{lang}"
        else:
            alias_kind = f"alt_{lang}"
        raw_aliases.setdefault(qid, set()).add((val, alias_kind, lang))

    # 3. P17 国 (終了除外済、有効 ISO2 が 1 件一意のときのみ採用: H5)
    countries_by_qid: dict[str, set[str]] = {}
    for row in country_rows:
        qid = extract_qid(str(row.get("qid") or ""))
        if not qid or qid not in by_qid or row.get("ended"):
            continue
        iso = str(row.get("iso") or "").strip().upper()
        if iso in valid_isos:
            countries_by_qid.setdefault(qid, set()).add(iso)

    # 4. P452 業種 (非 NULL canonical が 1 種一意のときのみ採用: H5)
    sectors_by_qid: dict[str, set[str]] = {}
    for row in industry_rows:
        qid = extract_qid(str(row.get("qid") or ""))
        iqid = extract_qid(str(row.get("industry_qid") or ""))
        if not qid or qid not in by_qid or not iqid:
            continue
        spec = sector_map.industry_map.get(iqid)
        if spec is not None and spec.canonical:
            sectors_by_qid.setdefault(qid, set()).add(spec.canonical)

    # 5. エンティティ構築
    qids_with_website: set[str] = set()
    qids_hk_domain: set[str] = set()
    qids_mo_domain: set[str] = set()
    for row in website_rows:
        q_w = extract_qid(str(row.get("qid") or ""))
        if q_w:
            qids_with_website.add(q_w)
            parsed_w = extract_host_and_reg_domain(str(row.get("url") or ""))
            if parsed_w is not None:
                if parsed_w[0].endswith(".hk"):
                    qids_hk_domain.add(q_w)
                elif parsed_w[0].endswith(".mo"):
                    qids_mo_domain.add(q_w)

    entities: list[dict[str, Any]] = []
    entity_kind_by_qid: dict[str, str] = {}
    aliases_out: list[tuple[str, str, str, str, str, int]] = []
    for qid in sorted(by_qid):
        name_ja = labels_ja.get(qid)
        name_en = labels_en.get(qid)
        canonical_name = name_ja or name_en
        if not canonical_name:
            continue
        rec = by_qid[qid]
        types = rec["types"]
        ekind = (
            "government"
            if any(type_by_qid[t].entity_kind == "government" for t in types)
            else "organization"
        )
        c_set = countries_by_qid.get(qid, set())
        country_iso = next(iter(c_set)) if len(c_set) == 1 else None
        # Wikidata では香港/マカオ組織の P17 が CN (Q148) になるため、HK/MO 証拠で ISO2 を補正
        if country_iso == "CN":
            lat_v, lon_v = rec["hq_lat"], rec["hq_lon"]
            in_hk_box = (
                lat_v is not None
                and lon_v is not None
                and 22.15 <= lat_v <= 22.56
                and 113.82 <= lon_v <= 114.44
            )
            in_mo_box = (
                lat_v is not None
                and lon_v is not None
                and 22.10 <= lat_v <= 22.22
                and 113.52 <= lon_v <= 113.60
            )
            en_l = (name_en or "").lower()
            ja_l = name_ja or ""
            if qid in qids_hk_domain or "hong kong" in en_l or "香港" in ja_l or in_hk_box:
                country_iso = "HK"
            elif (
                qid in qids_mo_domain
                or "macau" in en_l
                or "macao" in en_l
                or "マカオ" in ja_l
                or in_mo_box
            ):
                country_iso = "MO"

        s_set = set(sectors_by_qid.get(qid, set()))
        if not s_set:
            s_set = {c for t in types if (c := type_by_qid[t].canonical) is not None}
        sector_canonical = next(iter(s_set)) if len(s_set) == 1 else None

        if prune_low_signal:
            has_web = qid in qids_with_website
            keep = (
                name_ja is not None
                or rec["nta_corp_number"] is not None
                or "Q891723" in types
                or (ekind == "government" and has_web)
                or (
                    has_web
                    and sector_canonical is not None
                    and not (types <= {"Q2085381", "Q11032", "Q1616075"})
                )
            )
            if not keep:
                continue

        entity_kind_by_qid[qid] = ekind
        eid = f"wd:{qid}"
        entities.append(
            {
                "entity_id": eid,
                "cluster_id": eid,
                "entity_kind": ekind,
                "canonical_name": canonical_name,
                "canonical_name_ja": name_ja,
                "canonical_name_en": name_en,
                "country_iso": country_iso,
                "sector_canonical": sector_canonical,
                "nta_corp_number": rec["nta_corp_number"],
                "hq_lat": rec["hq_lat"],
                "hq_lon": rec["hq_lon"],
                "cve_count": 0,
                "source": "wikidata",
                "source_priority": WIKIDATA_PRIORITY,
                "external_ref": qid,
                "updated_at": ts,
            }
        )
        seen_alias_keys: set[tuple[str, str]] = set()
        seen_nkey_lang: set[tuple[str, str]] = set()
        alt_counts: dict[str, int] = {}
        ordered_aliases = sorted(
            raw_aliases.get(qid, set()),
            key=lambda item: (0 if item[1].startswith("label") else 1, len(item[0]), item[0]),
        )
        for raw_val, akind, lang in ordered_aliases:
            nkey = org_match_key(raw_val)
            if not nkey or (nkey, raw_val) in seen_alias_keys:
                continue
            if prune_low_signal:
                if (nkey, lang) in seen_nkey_lang:
                    continue
                if akind.startswith("alt"):
                    cnt = alt_counts.get(lang, 0)
                    if cnt >= 4:
                        continue
                    alt_counts[lang] = cnt + 1
                seen_nkey_lang.add((nkey, lang))
            seen_alias_keys.add((nkey, raw_val))
            aliases_out.append((nkey, eid, raw_val, akind, lang, WIKIDATA_PRIORITY))

    # 6. P856 公式ドメイン (複数許容、共有ホスティング除外: H5/H6)
    domains_seen: set[tuple[str, str]] = set()
    domains_out: list[tuple[str, str, str, int, str]] = []
    for row in website_rows:
        qid = extract_qid(str(row.get("qid") or ""))
        if not qid or qid not in entity_kind_by_qid:
            continue
        parsed = extract_host_and_reg_domain(str(row.get("url") or ""))
        if parsed is None:
            continue
        full_host, reg_domain, is_shared = parsed
        eid = f"wd:{qid}"
        if (eid, full_host) in domains_seen:
            continue
        domains_seen.add((eid, full_host))
        domains_out.append((eid, full_host, reg_domain, 1 if is_shared else 0, "wikidata"))

    # 7. P749 親組織 (終了除外・政府階層除外: H5) & P1366 後継/改称 (解散済かつ 1 件一意: H5)
    relations_seen: set[tuple[str, str, str]] = set()
    relations_out: list[tuple[str, str, str, str, str]] = []
    for row in parent_rows:
        child = extract_qid(str(row.get("qid") or ""))
        parent = extract_qid(str(row.get("parent_qid") or ""))
        if not child or not parent or child == parent or row.get("ended"):
            continue
        if child not in entity_kind_by_qid or parent not in entity_kind_by_qid:
            continue
        if entity_kind_by_qid[child] == "government" or entity_kind_by_qid[parent] == "government":
            continue
        key = (f"wd:{child}", "subsidiary_of", f"wd:{parent}")
        if key not in relations_seen:
            relations_seen.add(key)
            relations_out.append((*key, "wikidata", ts))

    succ_by_qid: dict[str, set[str]] = {}
    for row in replaced_rows:
        old_q = extract_qid(str(row.get("qid") or ""))
        new_q = extract_qid(str(row.get("replaced_by_qid") or ""))
        if not old_q or not new_q or old_q == new_q:
            continue
        if (
            old_q in entity_kind_by_qid
            and new_q in entity_kind_by_qid
            and by_qid[old_q]["dissolved"]
        ):
            succ_by_qid.setdefault(old_q, set()).add(new_q)
    for old_q, new_set in sorted(succ_by_qid.items()):
        if len(new_set) == 1:
            new_q = next(iter(new_set))
            key = (f"wd:{old_q}", "renamed_to", f"wd:{new_q}")
            if key not in relations_seen:
                relations_seen.add(key)
                relations_out.append((*key, "wikidata", ts))

    group_counts = {k: len(v) for k, v in group_qids.items()}
    return WikidataBundle(
        entities=tuple(entities),
        aliases=tuple(aliases_out),
        domains=tuple(domains_out),
        relations=tuple(relations_out),
        group_counts=group_counts,
    )


def apply_wikidata_rows(
    con: Any,
    bundle: WikidataBundle,
    *,
    version_tag: str,
    now_iso: str | None = None,
) -> dict[str, int]:
    """Wikidata バンドルを原子的に PG / SQLite の `kb_*` へ置換投入する。

    既存 `same_as` による `cluster_id` は外部 reconcile_clusters が再適用する前提とし、
    `source='wikidata'` の行のみを入れ替える。
    """
    ts = now_iso or datetime.now(UTC).isoformat()
    con.execute(
        "DELETE FROM kb_aliases WHERE entity_id IN "
        "(SELECT entity_id FROM kb_entities WHERE source = 'wikidata')"
    )
    con.execute("DELETE FROM kb_entity_domains WHERE source = 'wikidata'")
    con.execute("DELETE FROM kb_relations WHERE source = 'wikidata' AND rel_type != 'same_as'")
    con.execute("DELETE FROM kb_entities WHERE source = 'wikidata'")

    con.executemany(
        "INSERT INTO kb_entities "
        "(entity_id, cluster_id, entity_kind, canonical_name, canonical_name_ja, "
        "canonical_name_en, country_iso, sector_canonical, nta_corp_number, "
        "hq_lat, hq_lon, cve_count, source, source_priority, external_ref, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                e["entity_id"],
                e["cluster_id"],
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
        "INSERT INTO kb_entity_domains "
        "(entity_id, full_host, reg_domain, is_shared_host, source) "
        "VALUES (?, ?, ?, ?, ?)",
        list(bundle.domains),
    )
    con.executemany(
        "INSERT INTO kb_relations "
        "(src_entity_id, rel_type, dst_entity_id, source, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        list(bundle.relations),
    )
    con.execute(
        "INSERT INTO kb_meta "
        "(source, version_tag, norm_version, row_count, group_counts_json, "
        "ingested_at, license, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (source) DO UPDATE SET "
        "version_tag=excluded.version_tag, norm_version=excluded.norm_version, "
        "row_count=excluded.row_count, group_counts_json=excluded.group_counts_json, "
        "ingested_at=excluded.ingested_at, license=excluded.license, notes=excluded.notes",
        (
            "wikidata",
            version_tag,
            NORM_VERSION,
            len(bundle.entities),
            json.dumps(bundle.group_counts, sort_keys=True),
            ts,
            WIKIDATA_LICENSE,
            "WDQS split-query ingest",
        ),
    )
    con.commit()
    return {
        "entities": len(bundle.entities),
        "aliases": len(bundle.aliases),
        "domains": len(bundle.domains),
        "relations": len(bundle.relations),
    }
