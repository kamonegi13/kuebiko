"""Phase 1-14b: Morning Triage View バックエンド集計サービス (決定論・LLM 0 呼出)。

朝夕 5 分の単一起点として、直近窓 (既定 24h) の記事を以下 3 段で返す:
1. ``today_must_read``: レーン A1〜A4 (理由タグ付・日次上限適用・超過件数返却)
2. ``pir_highlights``: レーン B (PIR/SIR 一致・日次上限 15)
3. ``theatre_watch``: 10 戦域別 24h 件数 vs 90 日週平均基準率＋実カバー日数
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from src.cti.lane_classifier import (
    LaneArticleInput,
    apply_daily_lane_cap,
    classify_article_lanes,
    load_lane_config,
)
from src.storage.event_time import EVENT_TS_EXPR
from src.storage.run_history import RunHistoryRepository


def build_morning_triage(
    repo: RunHistoryRepository,
    *,
    hours: int = 24,
    now: datetime | None = None,
    public_safe: bool = False,
) -> dict[str, Any]:
    """Morning Triage View 用の 3 段 JSON ペイロードを構築する。"""
    from src.export.public_safety_query import (
        public_article_filter_sql,
        public_mask_specs_for_articles,
        scrub_public_payload,
    )

    at = now or datetime.now(UTC)
    since_iso = (at - timedelta(hours=max(1, min(hours, 168)))).isoformat()
    baseline_iso = (at - timedelta(days=90)).isoformat()
    cfg = load_lane_config()

    by_lane: dict[str, list[dict[str, Any]]] = defaultdict(list)
    theatre_recent: Counter[str] = Counter()
    theatre_90d: Counter[str] = Counter()
    observed_days: set[str] = set()

    ps_clause = ""
    ps_params: tuple[Any, ...] = ()
    if public_safe:
        ps_sql, ps_params = public_article_filter_sql("a")
        ps_clause = f" AND ({ps_sql})"
    with repo._connect() as conn:  # noqa: SLF001
        kev_cves = frozenset(
            str(r["cve"]).upper()
            for r in conn.execute("SELECT DISTINCT cve FROM kev_observations").fetchall()
            if r["cve"]
        )
        ts_expr = EVENT_TS_EXPR.format(a="a")
        rows = conn.execute(
            "SELECT a.article_id, a.title, a.url, a.summary, a.feed_title, a.category, "  # noqa: S608
            "       a.importance, a.posted_channel, a.routing_severity, a.routing_jp, "
            f"       a.victim_country_iso, a.pmesii_m, a.theatre, a.lanes_json, "
            f"       ({ts_expr}) AS event_ts "
            "FROM articles a "
            f"WHERE a.status = 'posted' AND ({ts_expr}) >= ?{ps_clause} "
            "ORDER BY event_ts DESC LIMIT 600",
            (since_iso, *ps_params),
        ).fetchall()

        aids = [str(r["article_id"]) for r in rows]
        pirs_by_aid: dict[str, list[str]] = defaultdict(list)
        cves_by_aid: dict[str, set[str]] = defaultdict(set)
        if aids:
            marks = ",".join("?" for _ in aids)
            for er in conn.execute(
                "SELECT article_id, entity_type, value FROM article_entities "  # noqa: S608
                f"WHERE entity_type IN ('pir','cve') AND article_id IN ({marks})",
                tuple(aids),
            ).fetchall():
                aid = str(er["article_id"])
                if er["entity_type"] == "pir":
                    pirs_by_aid[aid].append(str(er["value"]))
                else:
                    cves_by_aid[aid].add(str(er["value"]).upper())

        for r in rows:
            aid = str(r["article_id"])
            cls = classify_article_lanes(
                LaneArticleInput(
                    title=str(r["title"] or ""),
                    summary=str(r["summary"] or ""),
                    feed_title=str(r["feed_title"] or ""),
                    category=str(r["category"] or ""),
                    importance=str(r["importance"] or ""),
                    posted_channel=str(r["posted_channel"] or ""),
                    routing_severity=str(r["routing_severity"] or ""),
                    routing_jp=str(r["routing_jp"] or ""),
                    victim_country_iso=str(r["victim_country_iso"] or ""),
                    cves=frozenset(cves_by_aid.get(aid, ())),
                    pmesii_m=bool(r["pmesii_m"]),
                    pir_ids=tuple(pirs_by_aid.get(aid, ())),
                ),
                kev_cves=kev_cves,
                config=cfg,
            )
            theatre = str(r["theatre"] or "").strip().lower() or cls.theatre
            if theatre and theatre != "none":
                theatre_recent[theatre] += 1
            card = {
                "article_id": aid,
                "title": str(r["title"] or ""),
                "url": str(r["url"] or ""),
                "feed_title": str(r["feed_title"] or ""),
                "importance": str(r["importance"] or ""),
                "posted_channel": str(r["posted_channel"] or ""),
                "event_ts": str(r["event_ts"] or ""),
                "theatre": theatre,
                "lanes": list(cls.lanes),
                "reason_tags": list(cls.reason_tags),
                "priority_rank": cls.priority_rank,
                "has_lanes_json": bool(str(r["lanes_json"] or "").strip()),
            }
            for ln in cls.lanes:
                by_lane[ln].append(card)

        # 90 日戦域ベースライン (保存済 theatre 列のみ軽量集計、SQLite/PG 両互換 CAST)
        day_expr = f"SUBSTR(CAST(({ts_expr}) AS TEXT), 1, 10)"
        base_rows = conn.execute(
            f"SELECT a.theatre, {day_expr} AS day_str, COUNT(*) AS cnt "  # noqa: S608
            "FROM articles a "
            f"WHERE a.status = 'posted' AND ({ts_expr}) >= ? "
            f"GROUP BY a.theatre, {day_expr}",
            (baseline_iso,),
        ).fetchall()
        for br in base_rows:
            d = str(br["day_str"] or "")
            if len(d) == 10:
                observed_days.add(d)
            th = str(br["theatre"] or "").strip().lower()
            if th and th != "none":
                theatre_90d[th] += int(br["cnt"] or 0)

    must_read: dict[str, Any] = {}
    for ln in ("A1", "A2", "A3", "A4"):
        sl = apply_daily_lane_cap(ln, by_lane.get(ln, ()), config=cfg)
        must_read[ln] = {
            "cap": sl.cap,
            "total": sl.total_count,
            "overflow": sl.overflow_count,
            "items": list(sl.visible),
        }

    sl_b = apply_daily_lane_cap("B", by_lane.get("B", ()), config=cfg)
    pir_highlights: dict[str, Any] = {
        "cap": sl_b.cap,
        "total": sl_b.total_count,
        "overflow": sl_b.overflow_count,
        "items": list(sl_b.visible),
    }

    cov_days = len(observed_days)
    weeks = max(1.0, cov_days / 7.0)
    theatre_watch = [
        {
            "theatre": spec.id,
            "label_ja": spec.label_ja,
            "recent_count": theatre_recent.get(spec.id, 0),
            "baseline_90d_weekly_avg": round(theatre_90d.get(spec.id, 0) / weeks, 2),
            "baseline_coverage_days": cov_days,
        }
        for spec in cfg.theatres
        if spec.id != "none"
    ]

    payload: dict[str, Any] = {
        "generated_at": at.isoformat(),
        "window_hours": hours,
        "today_must_read": must_read,
        "pir_highlights": pir_highlights,
        "theatre_watch": theatre_watch,
        "note": "並列表示のみ・因果関係は未確認",
        "_meta_json_ok": bool(json.dumps(must_read, ensure_ascii=False)),
    }
    if public_safe and aids:
        specs = public_mask_specs_for_articles(repo, aids)
        for lane in must_read.values():
            lane["items"] = [
                scrub_public_payload(it, sp.forbidden, protected_names=sp.protected)
                if (sp := specs.get(str(it.get("article_id") or ""))) and sp.active
                else it
                for it in lane["items"]
            ]
        pir_highlights["items"] = [
            scrub_public_payload(it, sp.forbidden, protected_names=sp.protected)
            if (sp := specs.get(str(it.get("article_id") or ""))) and sp.active
            else it
            for it in pir_highlights["items"]
        ]
    return payload


__all__ = ["build_morning_triage"]
