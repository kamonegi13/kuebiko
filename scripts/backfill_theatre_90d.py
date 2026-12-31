"""Phase 1-13 / 1-14a: 過去 90 日記事への戦域・主題国・レーン 100% 決定論遡及スクリプト。

LLM 0 呼出・所要 <30 秒 (ライブ実測 29,689 件)。
``articles.subject_country_iso`` / ``articles.theatre`` / ``articles.lanes_json`` を
決定論ルール (``src.cti.lane_classifier``) で一括充填する。

Usage:
    PYTHONPATH=. uv run python scripts/backfill_theatre_90d.py --days 90
    PYTHONPATH=. uv run python scripts/backfill_theatre_90d.py --days 90 --apply
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from src.cti.lane_classifier import (
    LaneArticleInput,
    classify_article_lanes,
    load_lane_config,
)
from src.storage.run_history import RunHistoryRepository


def run_backfill(
    repo: RunHistoryRepository,
    *,
    days: int = 90,
    untranslated_only: bool = False,
    apply: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """過去 ``days`` 日の記事へ戦域・主題国・レーンを決定論付与する。"""
    at = now or datetime.now(UTC)
    since_iso = (at - timedelta(days=max(1, days))).isoformat()
    cfg = load_lane_config()

    with repo._connect() as conn:  # noqa: SLF001
        kev_cves = frozenset(
            str(r["cve"]).upper()
            for r in conn.execute("SELECT DISTINCT cve FROM kev_observations").fetchall()
            if r["cve"]
        )
        where_extra = " AND (body_ja IS NULL OR body_ja = '')" if untranslated_only else ""
        articles = conn.execute(
            "SELECT article_id, title, summary, feed_title, category, importance, "  # noqa: S608
            "       posted_channel, routing_severity, routing_jp, victim_country_iso, pmesii_m "
            f"FROM articles WHERE created_at >= ?{where_extra}",
            (since_iso,),
        ).fetchall()

        aids = [str(r["article_id"]) for r in articles]
        cves_by_aid: dict[str, set[str]] = defaultdict(set)
        pirs_by_aid: dict[str, list[str]] = defaultdict(list)
        ctry_by_aid: dict[str, set[str]] = defaultdict(set)
        exp_by_aid: dict[str, str] = {}
        conf_by_aid: dict[str, str] = {}

        chunk = 400
        for i in range(0, len(aids), chunk):
            part = aids[i : i + chunk]
            marks = ",".join("?" for _ in part)
            for er in conn.execute(
                "SELECT article_id, entity_type, value FROM article_entities "  # noqa: S608
                "WHERE entity_type IN ('cve','pir','involved_country') "
                f"AND article_id IN ({marks})",
                tuple(part),
            ).fetchall():
                aid = str(er["article_id"])
                et = str(er["entity_type"])
                val = str(er["value"] or "").strip()
                if not val:
                    continue
                if et == "cve":
                    cves_by_aid[aid].add(val.upper())
                elif et == "pir":
                    pirs_by_aid[aid].append(val)
                elif et == "involved_country":
                    ctry_by_aid[aid].add(val.upper())
            for ax in conn.execute(
                "SELECT article_id, exploitation, confirmation FROM article_severity_axes "  # noqa: S608
                f"WHERE article_id IN ({marks})",
                tuple(part),
            ).fetchall():
                exp_by_aid[str(ax["article_id"])] = str(ax["exploitation"] or "")
                conf_by_aid[str(ax["article_id"])] = str(ax["confirmation"] or "")

        theatre_counts: Counter[str] = Counter()
        lane_counts: Counter[str] = Counter()
        eager_cnt = 0
        updates: list[tuple[str | None, str, str, str]] = []

        for r in articles:
            aid = str(r["article_id"])
            inp = LaneArticleInput(
                title=str(r["title"] or ""),
                summary=str(r["summary"] or ""),
                feed_title=str(r["feed_title"] or ""),
                category=str(r["category"] or ""),
                importance=str(r["importance"] or ""),
                posted_channel=str(r["posted_channel"] or ""),
                routing_severity=str(r["routing_severity"] or ""),
                routing_jp=str(r["routing_jp"] or ""),
                victim_country_iso=str(r["victim_country_iso"] or ""),
                involved_countries=frozenset(ctry_by_aid.get(aid, ())),
                cves=frozenset(cves_by_aid.get(aid, ())),
                exploitation=exp_by_aid.get(aid, ""),
                confirmation=conf_by_aid.get(aid, ""),
                pmesii_m=bool(r["pmesii_m"]),
                pir_ids=tuple(pirs_by_aid.get(aid, ())),
            )
            res = classify_article_lanes(inp, kev_cves=kev_cves, config=cfg)
            theatre_counts[res.theatre] += 1
            for ln in res.lanes:
                lane_counts[ln] += 1
            if res.eager_translate:
                eager_cnt += 1
            updates.append((res.subject_country_iso, res.theatre, res.to_lanes_json(), aid))

        if apply and updates:
            conn.executemany(
                "UPDATE articles SET subject_country_iso = ?, theatre = ?, lanes_json = ? "
                "WHERE article_id = ?",
                updates,
            )

    return {
        "mode": "APPLIED" if apply else "DRY-RUN",
        "days": days,
        "processed": len(updates),
        "eager_translate": eager_cnt,
        "lane_counts": dict(lane_counts.most_common()),
        "theatre_counts": dict(theatre_counts.most_common()),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Deterministic 90d theatre & lane backfill")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--untranslated-only", action="store_true")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    out = run_backfill(
        RunHistoryRepository(),
        days=args.days,
        untranslated_only=args.untranslated_only,
        apply=args.apply,
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
