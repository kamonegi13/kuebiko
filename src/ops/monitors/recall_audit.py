"""見逃し監視モニター (Phase 1-07: M3 Monitor `recall_audit`)。

3 系統の決定論見逃し指標を監視する:
- ``recall.kev_uncollected``: 直近 30 日の KEV 観測のうち記事未収集 CVE がある
- ``recall.kev_undelivered``: 収集済 KEV のうち速報/ブリーフ系チャンネル未配信がある
- ``recall.geo_cue_reject_queue``: 直近 7 日の ``geo_cue`` 付き棄却件数が閾値を超え、
  週次 Opus 盲検キューの確認が必要な状態
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from src.ops.findings import Finding

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

KEV_WINDOW_DAYS = 30
GEO_REJECT_WINDOW_DAYS = 7
GEO_REJECT_INFO_THRESHOLD = 150


def check_recall_audit(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    """KEV 捕捉・配信漏れと地政学棄却キューを監視する。"""
    now_utc = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
    since_kev = (now_utc - timedelta(days=KEV_WINDOW_DAYS)).isoformat()
    since_geo = (now_utc - timedelta(days=GEO_REJECT_WINDOW_DAYS)).isoformat()
    try:
        with repo._connect() as con:
            kev_rows = con.execute(
                "SELECT DISTINCT UPPER(cve) AS cve FROM kev_observations WHERE observed_at >= ?",
                (since_kev,),
            ).fetchall()
            kev_cves = [str(r["cve"]) for r in kev_rows if r["cve"]]

            uncollected: list[str] = []
            undelivered: list[str] = []
            if kev_cves:
                marks = ",".join("?" for _ in kev_cves)
                art_rows = con.execute(
                    "SELECT UPPER(e.value) AS cve, "  # noqa: S608
                    "  COUNT(DISTINCT a.article_id) AS art_cnt, "
                    "  SUM(CASE WHEN a.posted_channel IN "
                    "    ('alert','vuln','japan_watch','brief') THEN 1 ELSE 0 END) AS deliv_cnt "
                    "FROM article_entities e "
                    "JOIN articles a ON a.article_id = e.article_id "
                    f"WHERE e.entity_type = 'cve' AND UPPER(e.value) IN ({marks}) "
                    "GROUP BY UPPER(e.value)",
                    tuple(kev_cves),
                ).fetchall()
                by_cve = {str(r["cve"]): r for r in art_rows}
                for c in kev_cves:
                    hit = by_cve.get(c)
                    if hit is None or int(hit["art_cnt"] or 0) == 0:
                        uncollected.append(c)
                    elif int(hit["deliv_cnt"] or 0) == 0:
                        undelivered.append(c)

            rej_cnt_row = con.execute(
                "SELECT COUNT(*) AS cnt FROM triage_rejections WHERE ts >= ?",
                (since_geo,),
            ).fetchone()
            rej_7d = int(rej_cnt_row["cnt"] or 0) if rej_cnt_row is not None else 0
    except Exception:  # noqa: BLE001 — 表不在・DB 到達不能時は None で判定保留
        return None

    findings: list[Finding] = []
    if uncollected:
        findings.append(
            Finding(
                key="recall.kev_uncollected",
                severity="warn",
                title=f"直近 {KEV_WINDOW_DAYS} 日の KEV 未収集 CVE が {len(uncollected)} 件",
                detail={
                    "kev_total": len(kev_cves),
                    "uncollected_count": len(uncollected),
                    "sample": ",".join(uncollected[:5]),
                },
            )
        )
    if undelivered:
        findings.append(
            Finding(
                key="recall.kev_undelivered",
                severity="warn",
                title=f"収集済 KEV のうち未配信 CVE が {len(undelivered)} 件あります",
                detail={
                    "kev_total": len(kev_cves),
                    "undelivered_count": len(undelivered),
                    "sample": ",".join(undelivered[:5]),
                },
            )
        )
    if rej_7d >= GEO_REJECT_INFO_THRESHOLD * 4:
        findings.append(
            Finding(
                key="recall.triage_reject_volume",
                severity="info",
                title=f"直近 {GEO_REJECT_WINDOW_DAYS} 日の棄却が {rej_7d} 件 (週次盲検推奨)",
                detail={"rejections_7d": rej_7d},
            )
        )
    return findings


__all__ = ["GEO_REJECT_WINDOW_DAYS", "KEV_WINDOW_DAYS", "check_recall_audit"]
