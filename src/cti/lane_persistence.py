"""Step A2 (1B / H6): 単一関数によるレーン・戦域分類の DB 再計算・永続化 SSoT。

取込 (``persistence.py``)・ランサム声明 (``ransomware_ingest.py``)・深刻度軸後追い
(``severity_axes_job.py``)・KEV 更新後の再計算・未分類バックフィルの全経路が、
この単一関数 ``recompute_and_save_article_lanes()`` を通して DB から完全な入力
(``articles`` + ``article_entities`` + ``article_severity_axes`` + ``kev_observations``)
を読み直すことで、部分入力によるレーン上書き消失を構造的に防止する。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from src.cti.asset_watchlist import load_asset_watchlist, match_watchlist_assets
from src.cti.lane_classifier import LaneArticleInput, classify_article_lanes, load_lane_config
from src.logging_config import get_logger
from src.storage.event_time import event_ts_dt_sql
from src.tools.epss_client import epss_a2_reason, load_cve_epss_map

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)


def _load_kev_cves(conn: object) -> frozenset[str]:
    try:
        rows = conn.execute("SELECT DISTINCT UPPER(cve) AS cve FROM kev_observations").fetchall()  # type: ignore[attr-defined]
        return frozenset(str(r["cve"]) for r in rows if r["cve"])
    except Exception:  # noqa: BLE001 — 軽量テスト DB に表が無い場合のみ空集合
        return frozenset()


def recompute_and_save_article_lanes(
    repo: RunHistoryRepository,
    article_ids: Sequence[str],
) -> int:
    """指定記事の全入力を DB から読み、レーン・戦域列を一括更新する。"""
    unique_ids = list(dict.fromkeys(aid.strip() for aid in article_ids if aid and aid.strip()))
    if not unique_ids:
        return 0

    lane_cfg = load_lane_config()
    watchlist_assets = load_asset_watchlist(db_path=repo.db_path)
    now_utc = datetime.now(UTC)
    updated = 0
    with repo._connect() as conn:  # noqa: SLF001
        kev_cves = _load_kev_cves(conn)
        for i in range(0, len(unique_ids), 200):
            chunk = unique_ids[i : i + 200]
            ph = ",".join("?" for _ in chunk)

            art_rows = conn.execute(
                "SELECT a.article_id, a.title, a.summary, a.feed_title, a.category, "  # noqa: S608
                "  a.importance, a.posted_channel, a.routing_severity, a.routing_jp, "
                "  a.victim_country_iso, a.pmesii_m, a.published_at, "
                "  s.exploitation AS axes_exploitation, s.confirmation AS axes_confirmation "
                "FROM articles a "
                "LEFT JOIN article_severity_axes s ON s.article_id = a.article_id "
                f"WHERE a.article_id IN ({ph})",
                tuple(chunk),
            ).fetchall()
            if not art_rows:
                continue

            cves_by: dict[str, set[str]] = defaultdict(set)
            inv_by: dict[str, set[str]] = defaultdict(set)
            pirs_by: dict[str, list[str]] = defaultdict(list)
            prods_by: dict[str, list[str]] = defaultdict(list)
            for er in conn.execute(
                "SELECT article_id, entity_type, value FROM article_entities "  # noqa: S608
                "WHERE entity_type IN ('cve', 'involved_country', 'pir', 'product') "
                f"AND article_id IN ({ph})",
                tuple(chunk),
            ).fetchall():
                aid = str(er["article_id"])
                etype = str(er["entity_type"])
                val = str(er["value"] or "").strip()
                if not val:
                    continue
                if etype == "cve":
                    cves_by[aid].add(val.upper())
                elif etype == "involved_country":
                    code = val.upper()
                    if len(code) == 2 and code.isalpha():
                        inv_by[aid].add(code)
                elif etype == "pir" and val not in pirs_by[aid]:
                    pirs_by[aid].append(val)
                elif etype == "product":
                    prods_by[aid].append(val)

            chunk_cves = {c for s in cves_by.values() for c in s}
            epss_map = load_cve_epss_map(conn, chunk_cves) if chunk_cves else {}

            seen_aids: set[str] = set()
            for r in art_rows:
                aid = str(r["article_id"])
                if aid in seen_aids:
                    continue
                seen_aids.add(aid)
                title = str(r["title"] or "")
                summary = str(r["summary"] or "")
                art_cves = frozenset(cves_by.get(aid, ()))
                art_pub: datetime | None = None
                raw_pub = str(r["published_at"] or "").strip()
                if raw_pub:
                    try:
                        art_pub = datetime.fromisoformat(raw_pub.replace("Z", "+00:00"))
                    except ValueError:
                        art_pub = None
                epss_high_recent = False
                epss_spike = False
                for cid in art_cves:
                    rec = epss_map.get(cid)
                    if rec is None:
                        continue
                    reason = epss_a2_reason(rec, cve_published_at=art_pub, now=now_utc)
                    if reason == "A2:epss_spike":
                        epss_spike = True
                    elif reason == "A2:epss_high":
                        epss_high_recent = True
                wl_hits = tuple(
                    a.label
                    for a in match_watchlist_assets(
                        title,
                        summary,
                        assets=watchlist_assets,
                        cna_products=prods_by.get(aid, ()),
                    )
                )
                inp = LaneArticleInput(
                    title=title,
                    summary=summary,
                    feed_title=str(r["feed_title"] or ""),
                    category=str(r["category"] or ""),
                    importance=str(r["importance"] or ""),
                    posted_channel=str(r["posted_channel"] or ""),
                    routing_severity=str(r["routing_severity"] or ""),
                    routing_jp=str(r["routing_jp"] or ""),
                    victim_country_iso=str(r["victim_country_iso"] or ""),
                    involved_countries=frozenset(inv_by.get(aid, ())),
                    cves=art_cves,
                    exploitation=str(r["axes_exploitation"] or ""),
                    confirmation=str(r["axes_confirmation"] or ""),
                    pmesii_m=bool(r["pmesii_m"]),
                    pir_ids=tuple(pirs_by.get(aid, ())),
                    epss_high_recent=epss_high_recent,
                    epss_spike=epss_spike,
                    watchlist_hits=wl_hits,
                )
                cls = classify_article_lanes(inp, kev_cves=kev_cves, config=lane_cfg)
                conn.execute(
                    "UPDATE articles SET lanes_json = ?, theatre = ?, subject_country_iso = ? "
                    "WHERE article_id = ?",
                    (cls.to_lanes_json(), cls.theatre, cls.subject_country_iso, aid),
                )
                updated += 1
    return updated


def recompute_unclassified_recent_lanes(
    repo: RunHistoryRepository,
    *,
    days: int = 7,
    limit: int = 200,
    now: datetime | None = None,
) -> int:
    """直近 ``days`` 日で ``lanes_json`` が未充填の記事を拾って一括分類する。"""
    ref = now or datetime.now(UTC)
    since = (ref - timedelta(days=days)).isoformat()
    dt_expr = event_ts_dt_sql("a.")
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            "SELECT DISTINCT a.article_id FROM articles a "  # noqa: S608
            f"WHERE (a.lanes_json IS NULL OR a.lanes_json = '') AND {dt_expr} >= datetime(?) "
            "LIMIT ?",
            (since, int(limit)),
        ).fetchall()
    aids = [str(r["article_id"]) for r in rows if r["article_id"]]
    return recompute_and_save_article_lanes(repo, aids)


def recompute_lanes_for_cves(repo: RunHistoryRepository, cves: Sequence[str]) -> int:
    """KEV 新規追加後に、該当 CVE を持つ記事のレーン (A2) を再計算する (H6)。"""
    norm = list(dict.fromkeys(c.strip().upper() for c in cves if c and c.strip()))
    if not norm:
        return 0
    aids_seen: list[str] = []
    seen_set: set[str] = set()
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(0, len(norm), 200):
            chunk = norm[i : i + 200]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT DISTINCT article_id FROM article_entities "  # noqa: S608
                f"WHERE entity_type = 'cve' AND UPPER(value) IN ({ph})",
                tuple(chunk),
            ).fetchall()
            for r in rows:
                aid = str(r["article_id"] or "")
                if aid and aid not in seen_set:
                    seen_set.add(aid)
                    aids_seen.append(aid)
    if not aids_seen:
        return 0
    n = recompute_and_save_article_lanes(repo, aids_seen)
    _log.info("kev_lanes_recomputed", cves=len(norm), articles=n)
    return n
