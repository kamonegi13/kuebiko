"""注目すべき脆弱性 (CVE) ↔ アクター相関 (精度優先・ノイズ除外)。

roundup / recap 記事の共起や各国政府のサイバー機関 (US NSA / Australia ASD 等) を混ぜないよう、
2 段階の根拠を明示して紐づける:
  - ``subject``: 記事の主体アクター帰属 (``articles.subject_actor_ids``、recap 除外)
  - ``mention``: 非 roundup (1 記事あたり actor<=2 かつ cve<=3、recap 除外) での共起言及
"""

from __future__ import annotations

import time
from typing import Any

from src.cti.actor_normalizer import load_actor_aliases
from src.cti.nisc_sectors import _CANONICAL_TO_NISC, NISC_SECTORS
from src.cti.threat_actor_doctrine import STATE_NATIONS
from src.logging_config import get_logger

_log = get_logger(__name__)
_CACHE_TTL_S = 60.0
_notable_cache: tuple[float, dict[str, dict[str, Any]]] | None = None

_MAX_ACTORS_PER_CARD = 4
_MAX_MENTION_ACTORS_PER_ARTICLE = 2
_MAX_MENTION_CVES_PER_ARTICLE = 3


def _adversary_map() -> dict[str, tuple[str, str | None]]:
    """``actor_id -> (canonical, nation)`` (敵性国家外の公的サイバー・情報機関は除外)。"""
    out: dict[str, tuple[str, str | None]] = {}
    for a in load_actor_aliases().actors:
        nat = a.nation.lower() if a.nation else None
        if a.kind == "organization" and nat not in STATE_NATIONS:
            continue
        out[a.id.lower()] = (a.canonical, nat)
    return out


def _collect_subject_links(
    con: Any,
    cve_set: set[str],
    adversaries: dict[str, tuple[str, str | None]],
) -> dict[str, dict[str, set[str]]]:
    rows = con.execute(
        "SELECT UPPER(c.value), a.subject_actor_ids, a.article_id "
        "FROM article_entities c "
        "JOIN articles a ON a.article_id = c.article_id "
        "WHERE c.entity_type = ? "
        "  AND a.article_type IS DISTINCT FROM ? "
        "  AND a.subject_actor_ids IS NOT NULL "
        "  AND a.subject_actor_ids != ? "
        "  AND a.subject_actor_ids != ?",
        ("cve", "recap", "", "[]"),
    ).fetchall()
    out: dict[str, dict[str, set[str]]] = {}
    for cve, raw_sids, aid in rows:
        cu = str(cve).upper()
        if cu not in cve_set:
            continue
        for part in str(raw_sids).split(","):
            actor_id = part.strip().lower()
            if actor_id in adversaries:
                out.setdefault(cu, {}).setdefault(actor_id, set()).add(str(aid))
    return out


def _collect_mention_links(
    con: Any,
    cve_set: set[str],
    adversaries: dict[str, tuple[str, str | None]],
) -> dict[str, dict[str, set[str]]]:
    rows = con.execute(
        "WITH art_stats AS ("
        "  SELECT article_id,"
        "    COUNT(DISTINCT CASE WHEN entity_type = ? THEN LOWER(value) END) AS n_act,"
        "    COUNT(DISTINCT CASE WHEN entity_type = ? THEN UPPER(value) END) AS n_cve"
        "  FROM article_entities GROUP BY article_id"
        ") "
        "SELECT UPPER(c.value), LOWER(a.value), c.article_id "
        "FROM article_entities c "
        "JOIN article_entities a ON a.article_id = c.article_id "
        "JOIN art_stats s ON s.article_id = c.article_id "
        "JOIN articles art ON art.article_id = c.article_id "
        "WHERE c.entity_type = ? AND a.entity_type = ? "
        "  AND art.article_type IS DISTINCT FROM ? "
        "  AND s.n_act <= ? AND s.n_cve <= ?",
        (
            "actor",
            "cve",
            "cve",
            "actor",
            "recap",
            _MAX_MENTION_ACTORS_PER_ARTICLE,
            _MAX_MENTION_CVES_PER_ARTICLE,
        ),
    ).fetchall()
    out: dict[str, dict[str, set[str]]] = {}
    for cve, actor_id, aid in rows:
        cu = str(cve).upper()
        al = str(actor_id).lower()
        if cu in cve_set and al in adversaries:
            out.setdefault(cu, {}).setdefault(al, set()).add(str(aid))
    return out


def build_actor_links_for_cves(
    con: Any,
    cves: set[str],
    *,
    adversaries: dict[str, tuple[str, str | None]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """CVE 集合に対し ``subject`` 優先で関連アクター一覧を返す。"""
    cve_set = {c.upper() for c in cves if c}
    if not cve_set:
        return {}
    adv = adversaries if adversaries is not None else _adversary_map()
    subj = _collect_subject_links(con, cve_set, adv)
    ment = _collect_mention_links(con, cve_set, adv)

    result: dict[str, list[dict[str, Any]]] = {}
    for cu in sorted(cve_set):
        merged: dict[str, tuple[str, int]] = {}
        for aid, aids in subj.get(cu, {}).items():
            merged[aid] = ("subject", len(aids))
        for aid, aids in ment.get(cu, {}).items():
            if aid not in merged:
                merged[aid] = ("mention", len(aids))
        if not merged:
            continue
        ranked = sorted(
            merged.items(),
            key=lambda kv: (0 if kv[1][0] == "subject" else 1, -kv[1][1], kv[0]),
        )[:_MAX_ACTORS_PER_CARD]
        result[cu] = [
            {
                "actor_id": aid,
                "canonical": adv[aid][0],
                "nation": adv[aid][1],
                "basis": basis,
                "count": cnt,
            }
            for aid, (basis, cnt) in ranked
        ]
    return result


def attach_actor_links(con: Any, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """注目脆弱性カード一覧へ ``actors`` 欄を付与した新しいリストを返す。"""
    all_cves = {str(c).upper() for card in cards for c in (card.get("cves") or [])}
    by_cve = build_actor_links_for_cves(con, all_cves)
    enriched: list[dict[str, Any]] = []
    for card in cards:
        best: dict[str, dict[str, Any]] = {}
        for raw_cve in card.get("cves") or []:
            for entry in by_cve.get(str(raw_cve).upper(), []):
                aid = entry["actor_id"]
                prev = best.get(aid)
                if prev is None or (entry["basis"] == "subject" and prev["basis"] != "subject"):
                    best[aid] = dict(entry)
                elif entry["basis"] == prev["basis"]:
                    prev["count"] = max(prev["count"], entry["count"])
        actors = sorted(
            best.values(),
            key=lambda e: (0 if e["basis"] == "subject" else 1, -e["count"], e["actor_id"]),
        )[:_MAX_ACTORS_PER_CARD]
        enriched.append({**card, "actors": actors})
    return enriched


def _load_notable_tier_map() -> dict[str, dict[str, Any]]:
    global _notable_cache
    now = time.monotonic()
    if _notable_cache is not None and now - _notable_cache[0] < _CACHE_TTL_S:
        return _notable_cache[1]
    from datetime import UTC, datetime

    from src.ui.services.overview import DEFAULT_DB_PATH, _connect
    from src.ui.services.vuln_notability_query import notable_cards_at

    con = _connect(DEFAULT_DB_PATH)
    try:
        cards = notable_cards_at(con, [datetime.now(UTC)], limit=None)[0]
    finally:
        con.close()
    tier_map: dict[str, dict[str, Any]] = {}
    for card in cards:
        for c in card.get("cves") or []:
            tier_map[str(c).upper()] = {
                "tier": str(card.get("tier") or ""),
                "kev": bool(card.get("kev")),
                "jp": str(card.get("jp") or ""),
            }
    _notable_cache = (now, tier_map)
    return tier_map


def build_cve_meta(cves: list[str] | tuple[str, ...]) -> dict[str, dict[str, Any]]:
    """アクターの ``top_cves`` へ KEV / 注目脆弱性階層 (T0–T3) を付与する。"""
    if not cves:
        return {}
    kev_set: frozenset[str] = frozenset()
    tier_map: dict[str, dict[str, Any]] = {}
    try:
        from src.ui.services.actor_history_distill import _kev_cve_set

        kev_set = _kev_cve_set()
    except Exception as e:  # noqa: BLE001 — 補助メタ失敗で詳細 API を落とさない
        _log.warning("actor_cve_kev_load_failed", error=type(e).__name__)
    try:
        tier_map = _load_notable_tier_map()
    except Exception as e:  # noqa: BLE001 — 補助メタ失敗で詳細 API を落とさない
        _log.warning("actor_cve_notable_load_failed", error=type(e).__name__)

    out: dict[str, dict[str, Any]] = {}
    for raw in cves:
        cu = str(raw).upper()
        info = tier_map.get(cu)
        is_kev = cu in kev_set or bool(info and info["kev"])
        tier = info["tier"] if info and info["tier"] else None
        if is_kev or tier is not None:
            out[cu] = {"kev": is_kev, "tier": tier, "jp": info["jp"] if info else ""}
    return out


def map_jpci_sectors(
    top_sectors: list[tuple[str, int]] | tuple[tuple[str, int], ...],
) -> list[dict[str, str]]:
    """アクターの ``top_sectors`` を NISC 重要インフラ分野 (JPCI 連携用) へ写像する。"""
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for raw_sec, _ in top_sectors:
        nisc_id = _CANONICAL_TO_NISC.get(str(raw_sec).strip().lower())
        if not nisc_id or nisc_id in seen:
            continue
        label = NISC_SECTORS.get(nisc_id)
        if not label:
            continue
        seen.add(nisc_id)
        out.append({"id": nisc_id, "label": label})
    return out
