"""Phase 1-17: 分析チャット用 2 新ツール (read-only・決定論)。

1. ``actor_graph_neighborhood``:
   - アクターの近傍関係グラフを ``event_edge_records`` から取得。
   - **``lineage`` エッジは SQL / Python 双方で恒久除外** (``same_actor`` / ``incident`` のみ)。
   - 関連被害組織の ``kb_entities`` 静的属性を補助添付。
2. ``theatre_cyber_timeline``:
   - 10 戦域 enum 厳格検証 (``config/cti/lanes_and_theatres.yaml``)。
   - ``EVENT_TS_EXPR`` を錨に、軍事/地政学事象とサイバー事象を並列 JSON で返却。
   - 直近 90 日週平均ベースライン・実カバー日数 (``baseline_coverage_days``)・
     ``note: "並列表示のみ・因果関係は未確認"`` を必須付与。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from src.cti.lane_classifier import classify_theatre, load_lane_config
from src.cti.vocab_sets import ADVERSARY_NATIONS
from src.storage.event_time import EVENT_TS_EXPR

#: 許可されるエッジ種別 (lineage は恒久除外)
ALLOWED_GRAPH_EDGE_TYPES: frozenset[str] = frozenset({"same_actor", "incident"})
CAUSALITY_DISCLAIMER = "並列表示のみ・因果関係は未確認"
_MIL_GEO_CATS: frozenset[str] = frozenset({"geopolitical", "policy", "military"})


def _clamp_int(value: object, *, lo: int, hi: int, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return default
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


async def actor_graph_neighborhood(args: dict[str, Any], ctx: Any) -> tuple[dict[str, Any], str]:
    """アクター名 (別名可) の近傍事象エッジを返す (``lineage`` 恒久除外)。"""
    from src.cti.actor_normalizer import load_actor_aliases

    raw_name = str(args.get("name") or "").strip()[:200]
    if not raw_name:
        return {"error": "name が空"}, "アクター近傍照会: name なし (skip)"
    days = _clamp_int(args.get("days"), lo=1, hi=365, default=120)
    limit = _clamp_int(args.get("limit"), lo=1, hi=15, default=8)
    include_incident = bool(args.get("include_incident_edges", True))

    registry = load_actor_aliases()
    entry = registry.find(raw_name)
    actor_id = entry.id if entry is not None else raw_name.lower()
    canonical = entry.canonical if entry is not None else raw_name

    allowed_types = ("same_actor", "incident") if include_incident else ("same_actor",)
    cutoff_iso = (datetime.now(UTC) - timedelta(days=days)).isoformat()

    edges: list[dict[str, Any]] = []
    victim_orgs: set[str] = set()
    kb_attrs: list[dict[str, Any]] = []

    with ctx.repo._connect() as conn:  # noqa: SLF001
        item_rows = conn.execute(
            "SELECT DISTINCT em.item_id, a.article_id "
            "FROM article_entities ae "
            "JOIN articles a ON a.article_id = ae.article_id "
            "JOIN event_item_members em ON em.article_id = a.article_id "
            "WHERE ae.entity_type = 'actor' AND LOWER(ae.value) = LOWER(?) "
            "  AND a.created_at >= ? "
            "LIMIT 100",
            (actor_id, cutoff_iso),
        ).fetchall()
        seed_items = sorted({str(r["item_id"]) for r in item_rows if r["item_id"]})
        seed_arts = sorted({str(r["article_id"]) for r in item_rows if r["article_id"]})

        if seed_items:
            imarks = ",".join("?" for _ in seed_items)
            emarks = ",".join("?" for _ in allowed_types)
            edge_rows = conn.execute(
                "SELECT item_a, item_b, edge_type, rel_type, score, tier, created_at "  # noqa: S608
                "FROM event_edge_records "
                f"WHERE edge_type IN ({emarks}) "
                f"  AND (item_a IN ({imarks}) OR item_b IN ({imarks})) "
                "ORDER BY COALESCE(score, 0) DESC, created_at DESC LIMIT ?",
                (*allowed_types, *seed_items, *seed_items, limit * 2),
            ).fetchall()
            for r in edge_rows:
                et = str(r["edge_type"] or "")
                # 二重防御: Python 側でも lineage を恒久除外
                if et not in ALLOWED_GRAPH_EDGE_TYPES:
                    continue
                edges.append(
                    {
                        "item_a": str(r["item_a"]),
                        "item_b": str(r["item_b"]),
                        "edge_type": et,
                        "rel_type": str(r["rel_type"] or ""),
                        "score": float(r["score"]) if r["score"] is not None else None,
                        "tier": str(r["tier"] or ""),
                    }
                )
                if len(edges) >= limit:
                    break

        if seed_arts:
            amarks = ",".join("?" for _ in seed_arts[:50])
            vorg_rows = conn.execute(
                "SELECT DISTINCT value FROM article_entities "  # noqa: S608
                f"WHERE entity_type = 'victim_org' AND article_id IN ({amarks}) LIMIT 10",
                tuple(seed_arts[:50]),
            ).fetchall()
            victim_orgs = {str(r["value"]) for r in vorg_rows if r["value"]}

        if victim_orgs:
            try:
                for org in sorted(victim_orgs)[:5]:
                    kb_row = conn.execute(
                        "SELECT canonical_name, hq_country, sector_canonical "
                        "FROM kb_entities WHERE LOWER(canonical_name) = LOWER(?) LIMIT 1",
                        (org,),
                    ).fetchone()
                    if kb_row is not None:
                        kb_attrs.append(
                            {
                                "org": str(kb_row["canonical_name"]),
                                "hq_country": str(kb_row["hq_country"] or ""),
                                "sector": str(kb_row["sector_canonical"] or ""),
                            }
                        )
            except Exception:  # noqa: BLE001 — kb_entities 未投入環境でも継続
                pass

    payload = {
        "actor_id": actor_id,
        "canonical": canonical,
        "window_days": days,
        "seed_events": len(seed_items),
        "edges": edges,
        "related_victims": sorted(victim_orgs),
        "kb_victim_attributes": kb_attrs,
    }
    return payload, f"アクター近傍「{canonical}」({days}日, エッジ {len(edges)} 件)"


async def theatre_cyber_timeline(args: dict[str, Any], ctx: Any) -> tuple[dict[str, Any], str]:
    """戦域別の海外軍事・安全保障事象とサイバー事象を並列表示 (90 日基準率併記)。"""
    cfg = load_lane_config()
    theatre = str(args.get("theatre") or "").strip().lower()
    if theatre not in cfg.valid_theatre_ids or theatre == "none":
        valid = sorted(t for t in cfg.valid_theatre_ids if t != "none")
        return (
            {"error": f"不正な theatre: {theatre!r}", "valid_theatres": valid},
            f"戦域タイムライン: 不正な戦域 {theatre} (skip)",
        )

    nation = str(args.get("nation") or "").strip().lower()
    if nation and nation not in ADVERSARY_NATIONS:
        return (
            {"error": f"nation は {sorted(ADVERSARY_NATIONS)} または空のみ"},
            f"戦域タイムライン: 不正な nation {nation} (skip)",
        )
    days = _clamp_int(args.get("days"), lo=7, hi=90, default=14)
    now = datetime.now(UTC)
    window_cutoff = (now - timedelta(days=days)).isoformat()
    baseline_cutoff = (now - timedelta(days=90)).isoformat()

    mil_events: list[dict[str, Any]] = []
    cyber_events: list[dict[str, Any]] = []
    baseline_90d_total = 0
    observed_days: set[str] = set()

    ts_expr = EVENT_TS_EXPR.format(a="a")
    with ctx.repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            f"SELECT a.article_id, a.title, a.summary, a.category, a.importance, "  # noqa: S608
            f"       a.victim_country_iso, a.pmesii_m, a.theatre, ({ts_expr}) AS event_ts "
            "FROM articles a "
            f"WHERE a.status = 'posted' AND ({ts_expr}) >= ? "
            "ORDER BY event_ts DESC LIMIT 2000",
            (baseline_cutoff,),
        ).fetchall()

        for r in rows:
            ev_ts = str(r["event_ts"] or "")
            if len(ev_ts) >= 10:
                observed_days.add(ev_ts[:10])
            row_theatre = str(r["theatre"] or "").strip().lower()
            if not row_theatre:
                v_iso = str(r["victim_country_iso"] or "").strip().upper()
                row_theatre = classify_theatre(
                    str(r["title"] or ""),
                    str(r["summary"] or ""),
                    [v_iso] if v_iso else (),
                    config=cfg,
                )
            if row_theatre != theatre:
                continue
            baseline_90d_total += 1
            if ev_ts < window_cutoff:
                continue

            cat = str(r["category"] or "").strip().lower()
            is_mil = bool(r["pmesii_m"]) or cat in _MIL_GEO_CATS
            item = {
                "article_id": str(r["article_id"]),
                "event_ts": ev_ts,
                "title": str(r["title"] or "")[:180],
                "category": cat,
                "importance": str(r["importance"] or ""),
                "summary": str(r["summary"] or "")[:200],
            }
            if is_mil and len(mil_events) < 15:
                mil_events.append(item)
            elif not is_mil and len(cyber_events) < 15:
                cyber_events.append(item)

    coverage_days = len(observed_days)
    weeks = max(1.0, coverage_days / 7.0)
    weekly_avg = round(baseline_90d_total / weeks, 2)

    payload = {
        "theatre": theatre,
        "nation": nation,
        "window_days": days,
        "military_geopolitical_events": mil_events,
        "cyber_events": cyber_events,
        "baseline_90d_total": baseline_90d_total,
        "baseline_90d_weekly_avg": weekly_avg,
        "baseline_coverage_days": coverage_days,
        "note": CAUSALITY_DISCLAIMER,
    }
    return (
        payload,
        f"戦域「{theatre}」({days}日: 軍事 {len(mil_events)} / サイバー {len(cyber_events)} 件)",
    )


__all__ = [
    "ALLOWED_GRAPH_EDGE_TYPES",
    "CAUSALITY_DISCLAIMER",
    "actor_graph_neighborhood",
    "theatre_cyber_timeline",
]
