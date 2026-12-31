"""情報源・本文取得・遮断・SIR 付与率低下の M3 監視 (JB-10 手順 6)。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from src.logging_config import get_logger
from src.ops.findings import Finding, source_sid
from src.storage.run_history import RunHistoryRepository
from src.storage.source_health_hygiene import (
    active_configured_source_keys,
    is_orphaned_health_row,
)

_log = get_logger(__name__)

_FAILURE_THRESHOLD = 3
_DENIED_24H_MIN = 3
_DEGRADATION_MIN_ARTICLES = 5
_DEGRADATION_RATIO = 0.6
_SIR_DROP_MIN_7D = 20
_SIR_DROP_RATIO = 0.5


def _check_host_blocks(state_path: Path) -> list[Finding]:
    if not state_path.is_file():
        return []
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, dict):
        return []
    out: list[Finding] = []
    for host, entry in sorted(raw.items()):
        if not isinstance(entry, dict):
            continue
        until = entry.get("next_probe_at")
        if until:
            out.append(
                Finding(
                    key=f"sources.host_blocked:{host}",
                    severity="warn",
                    title=f"ホスト遮断中: {host} (次回確認 {str(until)[:16]})",
                    detail={"host": str(host), "until": str(until)},
                )
            )
    return out


def check_sources(
    repo: RunHistoryRepository,
    now: datetime,
    *,
    host_block_path: Path | None = None,
) -> list[Finding]:
    """情報源の取得失敗・本文未取得・host 遮断・UA 劣化・SIR 付与率低下を返す。"""
    from src.tools.host_block import DEFAULT_STATE_PATH

    findings: list[Finding] = []

    # 1. sources.fetch_error:<sid> + JB-08 9 分類由来の異常 (url_collapse / parser / dead / blocked)
    from src.ui.services.source_class import classify_source

    since_30d = (now - timedelta(days=30)).isoformat()
    recent_feeds: set[str] = set()
    rej_counts: dict[str, int] = {}
    with repo._connect() as conn:  # noqa: SLF001
        for r in conn.execute(
            "SELECT DISTINCT feed_url, feed_title FROM articles WHERE created_at >= ?",
            (since_30d,),
        ).fetchall():
            if r["feed_url"]:
                recent_feeds.add(str(r["feed_url"]))
            if r["feed_title"]:
                recent_feeds.add(str(r["feed_title"]))
        try:
            for r in conn.execute(
                "SELECT feed_title, COUNT(*) AS n FROM triage_rejections"
                " WHERE ts >= ? GROUP BY feed_title",
                (since_30d,),
            ).fetchall():
                if r["feed_title"]:
                    rej_counts[str(r["feed_title"])] = int(r["n"] or 0)
        except Exception as e:  # noqa: BLE001 — 表が無い軽量テスト DB 向け
            _log.warning("sources_monitor_rejections_query_failed", error=str(e))

    active_keys = active_configured_source_keys(db_path=repo.db_path)
    for h in repo.list_source_fetch_health():
        if is_orphaned_health_row(h, active_keys, now):
            continue
        sid = source_sid(h.source_key)
        label = h.name or h.source_key
        has_recent = h.source_key in recent_feeds or (h.name and h.name in recent_feeds)
        cls = classify_source(
            h,
            now if has_recent else None,
            rej_counts.get(h.name, 0),
            now=now,
        )
        if cls == "blocked":
            findings.append(
                Finding(
                    key=f"sources.blocked:{sid}",
                    severity="warn",
                    title=(
                        f"取得遮断 (HTTP {h.last_http_status}): {label}"
                        f" ({h.consecutive_failures} 回)"
                    ),
                    detail={
                        "name": label,
                        "failures": h.consecutive_failures,
                        "status": int(h.last_http_status or 0),
                    },
                )
            )
        elif h.consecutive_failures >= _FAILURE_THRESHOLD:
            err = (h.last_error or "")[:160]
            findings.append(
                Finding(
                    key=f"sources.fetch_error:{sid}",
                    severity="warn",
                    title=f"取得連続失敗: {label} ({h.consecutive_failures} 回)",
                    detail={
                        "name": label,
                        "failures": h.consecutive_failures,
                        "last_error": err,
                    },
                )
            )
        elif cls == "url_collapse":
            findings.append(
                Finding(
                    key=f"sources.url_collapse:{sid}",
                    severity="warn",
                    title=f"URL 重複: {label} (提示 {h.items_offered} / 固有 {h.items_distinct})",
                    detail={
                        "name": label,
                        "items_offered": h.items_offered,
                        "items_distinct": h.items_distinct,
                    },
                )
            )
        elif cls == "parser":
            findings.append(
                Finding(
                    key=f"sources.parser:{sid}",
                    severity="warn",
                    title=f"抽出ゼロ: {label}",
                    detail={"name": label},
                )
            )
        elif cls == "dead":
            findings.append(
                Finding(
                    key=f"sources.dead:{sid}",
                    severity="info",
                    title=f"90 日超更新なし (配信停止疑い): {label}",
                    detail={
                        "name": label,
                        "newest_item_at": (
                            h.newest_item_at.isoformat() if h.newest_item_at else ""
                        ),
                    },
                )
            )

    # 2. sources.body_unavailable:<feed> (24h 遮断 3 件以上、または 7d 劣化)
    since_24h = (now - timedelta(hours=24)).isoformat()
    since_7d = (now - timedelta(days=7)).isoformat()
    since_35d = (now - timedelta(days=35)).isoformat()
    seen_body_feeds: set[str] = set()

    with repo._connect() as conn:  # noqa: SLF001
        denied_rows = conn.execute(
            """
            SELECT a.feed_title,
                   COUNT(*) AS n,
                   SUM(CASE WHEN EXISTS (
                       SELECT 1 FROM article_entities e
                       WHERE e.article_id = a.article_id AND e.entity_type = 'pir'
                   ) THEN 1 ELSE 0 END) AS sir_n
              FROM articles a
             WHERE a.created_at >= ?
               AND a.extraction_failure_reason IN ('host_blocked', 'access_denied')
               AND a.feed_title IS NOT NULL AND a.feed_title <> ''
             GROUP BY a.feed_title
            HAVING COUNT(*) >= ?
            """,
            (since_24h, _DENIED_24H_MIN),
        ).fetchall()
        for r in denied_rows:
            feed = str(r["feed_title"])
            n = int(r["n"] or 0)
            sir_n = int(r["sir_n"] or 0)
            sir_rate = round(sir_n / n, 3) if n else 0.0
            seen_body_feeds.add(feed)
            findings.append(
                Finding(
                    key=f"sources.body_unavailable:{feed}",
                    severity="warn",
                    title=f"遮断による本文未取得 (24h): {feed} ({n} 件、SIR 付与 {sir_rate:.0%})",
                    detail={"feed": feed, "n": n, "sir_rate": sir_rate},
                )
            )

        deg_rows = conn.execute(
            """
            SELECT feed_title,
                   COUNT(*) AS total,
                   SUM(CASE WHEN status = 'extract_failed' OR body_source = 'feed_summary'
                            THEN 1 ELSE 0 END) AS bad
              FROM articles
             WHERE created_at >= ?
               AND feed_title IS NOT NULL AND feed_title <> ''
             GROUP BY feed_title
            HAVING COUNT(*) >= ?
            """,
            (since_7d, _DEGRADATION_MIN_ARTICLES),
        ).fetchall()
        for r in deg_rows:
            feed = str(r["feed_title"])
            if feed in seen_body_feeds:
                continue
            total = int(r["total"] or 0)
            bad = int(r["bad"] or 0)
            if total and bad / total >= _DEGRADATION_RATIO:
                findings.append(
                    Finding(
                        key=f"sources.body_unavailable:{feed}",
                        severity="warn",
                        title=f"本文抽出劣化 (7d): {feed} ({bad}/{total} 件)",
                        detail={"feed": feed, "n": bad, "sir_rate": 0.0},
                    )
                )

        # 3. delivery.sir_drop:<feed> (直近 7d >= 20 件かつ SIR 率が前 28d の半分未満)
        sir_rows = conn.execute(
            """
            SELECT a.feed_title,
                   SUM(CASE WHEN a.created_at >= ? THEN 1 ELSE 0 END) AS n7,
                   SUM(CASE WHEN a.created_at >= ? AND EXISTS (
                       SELECT 1 FROM article_entities e
                       WHERE e.article_id = a.article_id AND e.entity_type = 'pir'
                   ) THEN 1 ELSE 0 END) AS sir7,
                   SUM(CASE WHEN a.created_at < ? THEN 1 ELSE 0 END) AS n28,
                   SUM(CASE WHEN a.created_at < ? AND EXISTS (
                       SELECT 1 FROM article_entities e
                       WHERE e.article_id = a.article_id AND e.entity_type = 'pir'
                   ) THEN 1 ELSE 0 END) AS sir28
              FROM articles a
             WHERE a.created_at >= ?
               AND a.status = 'posted'
               AND a.feed_title IS NOT NULL AND a.feed_title <> ''
             GROUP BY a.feed_title
            """,
            (since_7d, since_7d, since_7d, since_7d, since_35d),
        ).fetchall()
        for r in sir_rows:
            n7 = int(r["n7"] or 0)
            n28 = int(r["n28"] or 0)
            if n7 < _SIR_DROP_MIN_7D or n28 < _SIR_DROP_MIN_7D:
                continue
            rate_7d = int(r["sir7"] or 0) / n7
            rate_prior = int(r["sir28"] or 0) / n28
            if rate_prior > 0 and rate_7d < rate_prior * _SIR_DROP_RATIO:
                feed = str(r["feed_title"])
                findings.append(
                    Finding(
                        key=f"delivery.sir_drop:{feed}",
                        severity="warn",
                        title=(
                            f"SIR 付与率急落: {feed} (7d {rate_7d:.0%} vs 前28d {rate_prior:.0%})"
                        ),
                        detail={
                            "rate_7d": round(rate_7d, 3),
                            "rate_prior": round(rate_prior, 3),
                        },
                    )
                )

        # 4. sources.ua_degraded
        ua_row = conn.execute(
            "SELECT outcome, reason FROM job_last_run WHERE job_id = 'ua-health-check'"
        ).fetchone()
        if ua_row is not None and (
            str(ua_row["outcome"] or "") == "failed"
            or str(ua_row["reason"] or "") == "degraded_no_fix"
        ):
            findings.append(
                Finding(
                    key="sources.ua_degraded",
                    severity="warn",
                    title="本文取得 UA の健全性が低下 (自動修復不可)",
                    detail={"ratio": 0.0},
                )
            )

    # 5. sources.host_blocked:<host>
    findings.extend(_check_host_blocks(host_block_path or DEFAULT_STATE_PATH))
    return findings
