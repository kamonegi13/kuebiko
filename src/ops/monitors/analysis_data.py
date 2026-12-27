"""分析・データ鮮度・KEV・台帳未読・fill-rate 番兵の M3 監視。"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta

from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository

_STANDING_STALE_DAYS = 7


def _as_utc(raw: object) -> datetime:
    dt = raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw))
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def check_analysis_data(repo: RunHistoryRepository, now: datetime) -> list[Finding]:
    """常設の問い・製品鮮度・KEV・台帳未読・日次 fill-rate 番兵を Finding で返す。"""
    from src.cti.kev_rederive import summarize as summarize_rederive
    from src.cti.kev_rederive_store import fetch_recent as fetch_rederive_recent
    from src.ui.services.fill_rate_audit import (
        _BASELINE_MIN_PCT,
        _COLLAPSE_RATIO,
        METRICS,
        SENTINEL_KEYS,
        fetch_daily_rows,
    )
    from src.ui.services.kev_detection_watch import build_kev_detection_line
    from src.ui.services.kev_rederive_watch import WINDOW_DAYS as REDERIVE_WINDOW_DAYS
    from src.ui.services.ledger_unread_watch import (
        _SQL as UNREAD_SQL,
    )
    from src.ui.services.ledger_unread_watch import (
        OLDEST_WARN_HOURS,
        UNREAD_WARN,
    )
    from src.ui.services.source_health import _PRODUCT_FRESHNESS_LIMITS

    findings: list[Finding] = []

    # 1. analysis.standing_stale
    with contextlib.suppress(Exception):
        from src.ui.services.standing_posture import build_standing_posture

        cards = build_standing_posture()
        if cards:
            assessed = [str(c.get("assessed_at") or "") for c in cards if c.get("assessed_at")]
            if not assessed:
                findings.append(
                    Finding(
                        key="analysis.standing_stale",
                        severity="warn",
                        title="常設の問いの評価記録がありません",
                        detail={"last_evaluated": ""},
                    )
                )
            else:
                latest_iso = max(assessed)
                if (now - _as_utc(latest_iso)).days > _STANDING_STALE_DAYS:
                    findings.append(
                        Finding(
                            key="analysis.standing_stale",
                            severity="warn",
                            title=f"常設の問いの最終評価が {latest_iso[:10]} で停滞",
                            detail={"last_evaluated": latest_iso},
                        )
                    )

    # 2. analysis.product_stale:<product>
    with repo._connect() as conn:  # noqa: SLF001
        for label, table, where, limit_days in _PRODUCT_FRESHNESS_LIMITS:
            row = conn.execute(
                f"SELECT MAX(generated_at) AS ts FROM {table} {where}"  # noqa: S608 — 定数表
            ).fetchone()
            latest = row["ts"] if row is not None else None
            if not latest:
                findings.append(
                    Finding(
                        key=f"analysis.product_stale:{label}",
                        severity="warn",
                        title=f"定期製品「{label}」が未生成",
                        detail={"last_at": ""},
                    )
                )
            else:
                age_days = (now - _as_utc(latest)).days
                if age_days > limit_days:
                    findings.append(
                        Finding(
                            key=f"analysis.product_stale:{label}",
                            severity="warn",
                            title=(
                                f"定期製品「{label}」が {age_days} 日未更新 (上限 {limit_days} 日)"
                            ),
                            detail={"last_at": str(latest)},
                        )
                    )

        # 3. data.ledger_unread
        with contextlib.suppress(Exception):
            unread_rows = conn.execute(UNREAD_SQL).fetchall()
            if unread_rows:
                oldest = min(_as_utc(r["added_at"]) for r in unread_rows)
                hours = int((now - oldest).total_seconds() // 3600)
                if len(unread_rows) > UNREAD_WARN or hours > OLDEST_WARN_HOURS:
                    findings.append(
                        Finding(
                            key="data.ledger_unread",
                            severity="warn",
                            title=f"台帳の未読根拠が滞留: {len(unread_rows)} 件 (最古 {hours}h)",
                            detail={"count": len(unread_rows), "oldest_hours": hours},
                        )
                    )

        # 4. data.fill_rate:<metric> (日次番兵 3 指標)
        since_fill = (now - timedelta(days=35)).date().isoformat()
        cutoff_recent = (now - timedelta(days=7)).date().isoformat()
        for metric in METRICS:
            if metric.key not in SENTINEL_KEYS:
                continue
            with contextlib.suppress(Exception):
                daily = fetch_daily_rows(conn, metric, since_fill)
                rec_n = sum(n for d, n, _ in daily if d >= cutoff_recent)
                rec_f = sum(f for d, _, f in daily if d >= cutoff_recent)
                base_n = sum(n for d, n, _ in daily if d < cutoff_recent)
                base_f = sum(f for d, _, f in daily if d < cutoff_recent)
                rec_pct = 100.0 * rec_f / rec_n if rec_n else 0.0
                base_pct = 100.0 * base_f / base_n if base_n else 0.0
                if base_pct >= _BASELINE_MIN_PCT and rec_pct < base_pct * _COLLAPSE_RATIO:
                    findings.append(
                        Finding(
                            key=f"data.fill_rate:{metric.key}",
                            severity="warn",
                            title=(
                                f"抽出 7 日急落 ({metric.label}): "
                                f"{rec_pct:.0f}% (基準 {base_pct:.0f}%)"
                            ),
                            detail={"ratio": round(rec_pct / 100.0, 3)},
                        )
                    )

    # 5. data.kev_detection
    kev_line = build_kev_detection_line(repo, now=now)
    if kev_line and "⚠" in kev_line:
        findings.append(
            Finding(
                key="data.kev_detection",
                severity="warn",
                title=kev_line.replace("⚠️", "").replace("⚠", "").strip()[:200],
                detail={"summary": kev_line[:280]},
            )
        )

    # 6. data.kev_rederive
    with contextlib.suppress(Exception):
        summary = summarize_rederive(
            fetch_rederive_recent(repo, since=now - timedelta(days=REDERIVE_WINDOW_DAYS))
        )
        if summary.up > 0:
            findings.append(
                Finding(
                    key="data.kev_rederive",
                    severity="info",
                    title=(
                        f"KEV 再導出 (shadow): {REDERIVE_WINDOW_DAYS} 日で "
                        f"{summary.n} 件中 S3 昇格 {summary.up} 件"
                    ),
                    detail={"processed": summary.n, "up": summary.up},
                )
            )

    return findings
