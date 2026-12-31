"""PIR 健全性ライフサイクル監視 (Phase 1-07: M3 Monitor `pir_lifecycle`)。

決定論で以下 3 種の PIR 健全性低下を検知する:
- ``pir.too_broad:<pir_id>``: 直近 30 日の全投稿記事の 15% 超に一致する過広 PIR
- ``pir.duplicate_overlap:<a__b>``: 2 つの PIR の一致集合 Jaccard 係数が 0.70 超
- ``pir.stale_zero_high:<pir_id>``: 直近 60 日で 5 件以上一致するが high/critical が 0 件
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from src.ops.findings import Finding
from src.storage.event_time import event_ts_dt_sql

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

BROAD_SHARE_THRESHOLD = 0.15
MIN_CORPUS_ARTICLES = 50
JACCARD_OVERLAP_THRESHOLD = 0.70
MIN_OVERLAP_ARTICLES = 10
STALE_MIN_MATCHES = 5


def check_pir_lifecycle(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    """30d/60d の PIR 一致分布から過広・重複・陳腐化を検知する。"""
    now_utc = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
    since_30d = (now_utc - timedelta(days=30)).isoformat()
    since_60d = (now_utc - timedelta(days=60)).isoformat()
    dt_expr = event_ts_dt_sql("a.")
    with repo._connect() as con:
        tot_row = con.execute(
            "SELECT COUNT(DISTINCT a.article_id) AS cnt FROM articles a "  # noqa: S608
            f"WHERE a.status = 'posted' AND {dt_expr} >= datetime(?)",
            (since_30d,),
        ).fetchone()
        total_30d = int(tot_row["cnt"] or 0) if tot_row is not None else 0

        rows_30d = con.execute(
            "SELECT e.value AS pir_id, e.article_id "  # noqa: S608
            "FROM article_entities e "
            "JOIN articles a ON a.article_id = e.article_id "
            f"WHERE e.entity_type = 'pir' AND a.status = 'posted' AND {dt_expr} >= datetime(?)",
            (since_30d,),
        ).fetchall()

        rows_60d = con.execute(
            "SELECT e.value AS pir_id, "  # noqa: S608
            "  COUNT(DISTINCT e.article_id) AS tot_cnt, "
            "  COUNT(DISTINCT CASE WHEN a.importance IN ('high','critical') "
            "    THEN e.article_id END) AS hi_cnt "
            "FROM article_entities e "
            "JOIN articles a ON a.article_id = e.article_id "
            f"WHERE e.entity_type = 'pir' AND a.status = 'posted' AND {dt_expr} >= datetime(?) "
            "GROUP BY e.value",
            (since_60d,),
        ).fetchall()

    arts_by_pir: dict[str, set[str]] = defaultdict(set)
    for r in rows_30d:
        pid = str(r["pir_id"] or "").strip()
        aid = str(r["article_id"] or "").strip()
        if pid and aid:
            arts_by_pir[pid].add(aid)

    findings: list[Finding] = []
    if total_30d >= MIN_CORPUS_ARTICLES:
        for pid, aset in sorted(arts_by_pir.items()):
            share = len(aset) / total_30d
            if share > BROAD_SHARE_THRESHOLD:
                findings.append(
                    Finding(
                        key=f"pir.too_broad:{pid}",
                        severity="warn",
                        title=f"過広 PIR: {pid} が 30 日記事の {share * 100:.1f}% に一致",
                        detail={
                            "pir_id": pid,
                            "matched_30d": len(aset),
                            "total_30d": total_30d,
                            "share_pct": round(share * 100.0, 2),
                        },
                    )
                )

    pir_ids = sorted(pid for pid, aset in arts_by_pir.items() if len(aset) >= MIN_OVERLAP_ARTICLES)
    for i, pa in enumerate(pir_ids):
        sa = arts_by_pir[pa]
        for pb in pir_ids[i + 1 :]:
            sb = arts_by_pir[pb]
            union = len(sa | sb)
            if union == 0:
                continue
            jacc = len(sa & sb) / union
            if jacc > JACCARD_OVERLAP_THRESHOLD:
                findings.append(
                    Finding(
                        key=f"pir.duplicate_overlap:{pa}__{pb}",
                        severity="info",
                        title=f"重複 PIR 候補: {pa} と {pb} の重複度 Jaccard={jacc:.2f}",
                        detail={
                            "pir_a": pa,
                            "pir_b": pb,
                            "jaccard": round(jacc, 3),
                            "overlap": len(sa & sb),
                        },
                    )
                )

    for r in rows_60d:
        pid = str(r["pir_id"] or "").strip()
        tot = int(r["tot_cnt"] or 0)
        hi = int(r["hi_cnt"] or 0)
        if pid and tot >= STALE_MIN_MATCHES and hi == 0:
            findings.append(
                Finding(
                    key=f"pir.stale_zero_high:{pid}",
                    severity="info",
                    title=f"低重要度偏重 PIR: {pid} は 60 日 {tot} 件中 high/critical が 0 件",
                    detail={"pir_id": pid, "matched_60d": tot, "high_60d": 0},
                )
            )
    return findings


__all__ = [
    "BROAD_SHARE_THRESHOLD",
    "JACCARD_OVERLAP_THRESHOLD",
    "check_pir_lifecycle",
]
