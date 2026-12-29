"""ソース横断クラスタ統合 (`same_as` / `cluster_id`) と未レビュー衝突検査 (KB-1-05 / C-A)。

統合優先順位:
1. 13 桁法人番号一致: ``nta_gov:<corp_number>`` ↔ ``wd:*`` (Wikidata P3225)
2. 非共有公式ドメイン 1 対 1 一致: ``vendor:*`` ↔ ``wd:*``
3. 人手確認済みリンク表 (``config/cti/kb_curated_links.yaml``):
   ``ci:*`` / ``nta_gov:*`` / ``vendor:*`` ↔ ``wd:*``

さらに層間の未レビュー ``norm_key`` 衝突 (``distinct_pairs`` に未登録) を全量検出し、
``kb_meta.group_counts_json["unreconciled_collisions"]`` へ記録して M3 所見へ連携する。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from src.cti.ci_operator_roster import load_operators
from src.cti.vendors_vocab import load_vendors_vocab
from src.kb.normalize import org_match_key
from src.kb.store import DEFAULT_CURATED_LINKS_PATH


@dataclass(frozen=True)
class CollisionCandidate:
    norm_key: str
    src_id: str
    src_name: str
    dst_id: str
    dst_name: str
    dst_country: str | None
    dst_sector: str | None


@dataclass(frozen=True)
class ReconcileReport:
    corp_links: int
    domain_links: int
    curated_links: int
    updated_clusters: int
    unreconciled_collisions: tuple[CollisionCandidate, ...]


def _row_get(row: Any, idx: int, key: str) -> Any:
    return row[key] if hasattr(row, "keys") else row[idx]


def load_curated_links_file(
    path: Path = DEFAULT_CURATED_LINKS_PATH,
) -> tuple[dict[str, str], frozenset[tuple[str, str]]]:
    """``links`` (src→dst) と ``distinct_pairs`` (別実体確認済ペア) を読む。"""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}, frozenset()
    if not isinstance(raw, dict):
        return {}, frozenset()
    links: dict[str, str] = {}
    for item in raw.get("links") or []:
        if isinstance(item, dict) and item.get("src") and item.get("dst"):
            links[str(item["src"]).strip()] = str(item["dst"]).strip()
    distinct: set[tuple[str, str]] = set()
    for pair in raw.get("distinct_pairs") or []:
        if isinstance(pair, dict) and pair.get("a") and pair.get("b"):
            a, b = sorted((str(pair["a"]).strip(), str(pair["b"]).strip()))
            distinct.add((a, b))
    return links, frozenset(distinct)


def reconcile_clusters_in_conn(
    con: Any,
    *,
    curated_links_path: Path = DEFAULT_CURATED_LINKS_PATH,
    apply: bool = False,
    now_iso: str | None = None,
) -> ReconcileReport:
    """``kb_entities`` / ``kb_relations`` をクラスタ統合し未レビュー衝突を返す。"""
    ts = now_iso or datetime.now(UTC).isoformat()
    curated_map, distinct_pairs = load_curated_links_file(curated_links_path)

    # 1. 全 Tier B エンティティ読込
    ent_rows = con.execute(
        "SELECT entity_id, cluster_id, entity_kind, canonical_name, country_iso, "
        "sector_canonical, nta_corp_number, source FROM kb_entities"
    ).fetchall()
    entities: dict[str, dict[str, Any]] = {}
    wd_by_corp: dict[str, list[str]] = {}
    for r in ent_rows:
        eid = str(_row_get(r, 0, "entity_id"))
        rec = {
            "entity_id": eid,
            "cluster_id": str(_row_get(r, 1, "cluster_id")),
            "entity_kind": str(_row_get(r, 2, "entity_kind")),
            "canonical_name": str(_row_get(r, 3, "canonical_name")),
            "country_iso": _row_get(r, 4, "country_iso"),
            "sector_canonical": _row_get(r, 5, "sector_canonical"),
            "nta_corp_number": _row_get(r, 6, "nta_corp_number"),
            "source": str(_row_get(r, 7, "source")),
        }
        entities[eid] = rec
        if rec["source"] == "wikidata" and rec["nta_corp_number"]:
            wd_by_corp.setdefault(str(rec["nta_corp_number"]), []).append(eid)

    # 2. 法人番号一致: nta_gov:* -> wd:* (1 対 1 のみ自動統合)
    same_as: dict[str, str] = {}
    corp_links = 0
    for eid, rec in sorted(entities.items()):
        if rec["source"] == "nta_gov" and rec["nta_corp_number"]:
            matches = wd_by_corp.get(str(rec["nta_corp_number"]), [])
            if len(matches) == 1:
                same_as[eid] = matches[0]
                corp_links += 1

    # 3. 非共有公式ドメイン一致 (将来 vendor にドメインが付いたとき用)
    dom_rows = con.execute(
        "SELECT entity_id, reg_domain FROM kb_entity_domains WHERE is_shared_host = 0"
    ).fetchall()
    wd_by_reg: dict[str, set[str]] = {}
    non_wd_by_reg: dict[str, set[str]] = {}
    for r in dom_rows:
        eid = str(_row_get(r, 0, "entity_id"))
        reg = str(_row_get(r, 1, "reg_domain"))
        if eid.startswith("wd:"):
            wd_by_reg.setdefault(reg, set()).add(eid)
        else:
            non_wd_by_reg.setdefault(reg, set()).add(eid)
    domain_links = 0
    for reg, srcs in sorted(non_wd_by_reg.items()):
        wds = wd_by_reg.get(reg, set())
        if len(srcs) == 1 and len(wds) == 1:
            s_id = next(iter(srcs))
            d_id = next(iter(wds))
            if s_id not in same_as:
                same_as[s_id] = d_id
                domain_links += 1

    # 4. 人手確認済み curated links (最優先で上書き)
    curated_count = 0
    for src_id, dst_id in sorted(curated_map.items()):
        if src_id in entities and dst_id in entities:
            same_as[src_id] = dst_id
            curated_count += 1

    # 5. apply: kb_entities.cluster_id と kb_relations(same_as) を更新
    updated = 0
    if apply:
        con.execute("DELETE FROM kb_relations WHERE rel_type = 'same_as'")
        for src_id, dst_id in sorted(same_as.items()):
            if entities[src_id]["cluster_id"] != dst_id:
                updated += 1
            entities[src_id]["cluster_id"] = dst_id
            con.execute(
                "UPDATE kb_entities SET cluster_id = ? WHERE entity_id = ?",
                (dst_id, src_id),
            )
            con.execute(
                "INSERT INTO kb_relations "
                "(src_entity_id, rel_type, dst_entity_id, source, updated_at) "
                "VALUES (?, 'same_as', ?, 'reconcile', ?) "
                "ON CONFLICT (src_entity_id, rel_type, dst_entity_id) DO NOTHING",
                (src_id, dst_id, ts),
            )
    else:
        for src_id, dst_id in same_as.items():
            if entities[src_id]["cluster_id"] != dst_id:
                updated += 1
            entities[src_id]["cluster_id"] = dst_id

    # 6. 層間の未レビュー norm_key 衝突を検出 (ci:* / nta_gov:* / vendor:* vs wd:*)
    alias_rows = con.execute("SELECT norm_key, entity_id FROM kb_aliases").fetchall()
    wd_by_key: dict[str, set[str]] = {}
    other_by_key: dict[str, set[str]] = {}
    for r in alias_rows:
        nk = str(_row_get(r, 0, "norm_key"))
        eid = str(_row_get(r, 1, "entity_id"))
        ent_rec = entities.get(eid)
        if ent_rec is None or ent_rec["entity_kind"] == "product":
            continue
        if eid.startswith("wd:"):
            wd_by_key.setdefault(nk, set()).add(eid)
        elif eid.startswith(("nta_gov:", "vendor:")):
            other_by_key.setdefault(nk, set()).add(eid)

    # Tier A jp_ci_operators および vendors.yaml (curated_vendor) も衝突検査に含める
    tier_a_names: dict[str, str] = {}
    for op in load_operators():
        cid = f"ci:{op.id}"
        tier_a_names[cid] = op.canonical
        for name in (op.canonical, *op.aliases):
            nk = org_match_key(name)
            if nk:
                other_by_key.setdefault(nk, set()).add(cid)
    vocab = load_vendors_vocab()
    for vname in sorted(set(vocab.vendors) | set(vocab.ai_platforms)):
        nk = org_match_key(vname)
        if not nk:
            continue
        vid = f"vendor:{nk}"
        if vid not in entities:
            tier_a_names[vid] = vname
            other_by_key.setdefault(nk, set()).add(vid)

    collisions: list[CollisionCandidate] = []
    seen_pairs: set[tuple[str, str]] = set()
    for nk, src_ids in sorted(other_by_key.items()):
        wd_ids = wd_by_key.get(nk)
        if not wd_ids:
            continue
        for s_id in sorted(src_ids):
            s_cluster = (
                curated_map.get(s_id, s_id)
                if s_id in tier_a_names
                else entities[s_id]["cluster_id"]
            )
            for w_id in sorted(wd_ids):
                w_cluster = entities[w_id]["cluster_id"]
                if s_cluster == w_cluster:
                    continue
                s_pair = sorted((s_id, w_id))
                pair = (s_pair[0], s_pair[1])
                if pair in distinct_pairs or pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                s_name = (
                    tier_a_names[s_id] if s_id in tier_a_names else entities[s_id]["canonical_name"]
                )
                w_rec = entities[w_id]
                collisions.append(
                    CollisionCandidate(
                        norm_key=nk,
                        src_id=s_id,
                        src_name=s_name,
                        dst_id=w_id,
                        dst_name=str(w_rec["canonical_name"]),
                        dst_country=w_rec["country_iso"],
                        dst_sector=w_rec["sector_canonical"],
                    )
                )

    if apply:
        # M3 監視 (kb_health) が拾えるよう nvd_cpe/wikidata メタへ未レビュー衝突件数を記録
        meta_row = con.execute(
            "SELECT source, group_counts_json FROM kb_meta WHERE source IN ('nvd_cpe', 'wikidata') "
            "ORDER BY source LIMIT 1"
        ).fetchone()
        if meta_row is not None:
            msrc = str(_row_get(meta_row, 0, "source"))
            try:
                gc = json.loads(str(_row_get(meta_row, 1, "group_counts_json") or "{}"))
            except ValueError:
                gc = {}
            if not isinstance(gc, dict):
                gc = {}
            gc["unreconciled_collisions"] = len(collisions)
            con.execute(
                "UPDATE kb_meta SET group_counts_json = ? WHERE source = ?",
                (json.dumps(gc, sort_keys=True), msrc),
            )
        con.commit()

    return ReconcileReport(
        corp_links=corp_links,
        domain_links=domain_links,
        curated_links=curated_count,
        updated_clusters=updated,
        unreconciled_collisions=tuple(collisions),
    )
