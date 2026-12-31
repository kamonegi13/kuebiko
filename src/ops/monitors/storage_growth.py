"""ストレージ増大 & 復元訓練鮮度監視 (Phase 1-07: M3 Monitor `storage_growth`)。

- ``storage.rehearsal_stale``: ``data/backups/rehearsal_ok.json`` の最終成功が 45 日超または不在
  (``READ_ONLY=1`` コンテナでは抑止)
- ``storage.articles_growth``: ``articles`` 行数が上限閾値超過
- ``storage.edge_growth``: ``event_edge_records`` 行数が上限閾値超過
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from src.ops.findings import Finding
from src.tools import env

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

DEFAULT_REHEARSAL_OK_PATH = Path("data/backups/rehearsal_ok.json")
REHEARSAL_MAX_AGE_DAYS = 45
ARTICLES_WARN_ROWS = 500_000
EDGES_WARN_ROWS = 2_000_000


def _is_readonly() -> bool:
    return env.flag("READ_ONLY", "0").strip().lower() in ("1", "true", "yes", "on")


def check_storage_growth(
    repo: RunHistoryRepository,
    now: datetime,
    *,
    rehearsal_ok_path: Path = DEFAULT_REHEARSAL_OK_PATH,
    articles_warn_rows: int = ARTICLES_WARN_ROWS,
    edges_warn_rows: int = EDGES_WARN_ROWS,
) -> list[Finding] | None:
    """主要テーブルの肥大化と DB 復元訓練の鮮度を監視する。"""
    now_utc = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
    try:
        with repo._connect() as con:
            art_row = con.execute("SELECT COUNT(*) AS cnt FROM articles").fetchone()
            articles_cnt = int(art_row["cnt"] or 0) if art_row is not None else 0
            try:
                edge_row = con.execute("SELECT COUNT(*) AS cnt FROM event_edge_records").fetchone()
                edges_cnt = int(edge_row["cnt"] or 0) if edge_row is not None else 0
            except Exception:  # noqa: BLE001 — 未作成環境でも articles/rehearsal は続行
                edges_cnt = 0
    except Exception:  # noqa: BLE001
        return None

    findings: list[Finding] = []
    if articles_cnt >= articles_warn_rows:
        findings.append(
            Finding(
                key="storage.articles_growth",
                severity="warn",
                title=f"articles 表が {articles_cnt:,} 行に到達 (閾値 {articles_warn_rows:,})",
                detail={"articles_rows": articles_cnt, "threshold": articles_warn_rows},
            )
        )
    if edges_cnt >= edges_warn_rows:
        findings.append(
            Finding(
                key="storage.edge_growth",
                severity="warn",
                title=f"event_edge_records 表が {edges_cnt:,} 行に到達 (閾値 {edges_warn_rows:,})",
                detail={"edge_rows": edges_cnt, "threshold": edges_warn_rows},
            )
        )

    if not _is_readonly():
        age_days: int | None = None
        if rehearsal_ok_path.is_file():
            try:
                data = json.loads(rehearsal_ok_path.read_text(encoding="utf-8"))
                ts_epoch = int(data.get("ts_epoch", 0))
                if ts_epoch > 0:
                    age_days = max(0, int((now_utc.timestamp() - ts_epoch) // 86400))
            except (ValueError, OSError, TypeError):
                age_days = None
        if age_days is None:
            findings.append(
                Finding(
                    key="storage.rehearsal_stale",
                    severity="warn",
                    title="DB 復元訓練の成功記録 (rehearsal_ok.json) が見つかりません",
                    detail={"path": str(rehearsal_ok_path)},
                )
            )
        elif age_days > REHEARSAL_MAX_AGE_DAYS:
            findings.append(
                Finding(
                    key="storage.rehearsal_stale",
                    severity="warn",
                    title=(
                        f"DB 復元訓練の最終成功から {age_days} 日経過 "
                        f"(上限 {REHEARSAL_MAX_AGE_DAYS} 日)"
                    ),
                    detail={"age_days": age_days, "limit_days": REHEARSAL_MAX_AGE_DAYS},
                )
            )
    return findings


__all__ = [
    "ARTICLES_WARN_ROWS",
    "DEFAULT_REHEARSAL_OK_PATH",
    "EDGES_WARN_ROWS",
    "REHEARSAL_MAX_AGE_DAYS",
    "check_storage_growth",
]
