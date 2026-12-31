"""ストレージ増大監視 (Phase 1-07 / Step B4 2D-Local: M3 Monitor `storage_growth`)。

- ``storage.articles_growth``: ``articles`` 行数が上限閾値超過
- ``storage.edge_growth``: ``event_edge_records`` 行数が上限閾値超過
(DB 復元訓練の鮮度監視は ``src/ops/host_findings.py`` の ``backup.rehearsal_stale`` へ一本化)
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from src.ops.findings import Finding

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

ARTICLES_WARN_ROWS = 500_000
EDGES_WARN_ROWS = 2_000_000


def check_storage_growth(
    repo: RunHistoryRepository,
    now: datetime,  # noqa: ARG001 — Monitor インタフェース整合
    *,
    articles_warn_rows: int = ARTICLES_WARN_ROWS,
    edges_warn_rows: int = EDGES_WARN_ROWS,
) -> list[Finding] | None:
    """主要テーブルの肥大化を監視する。"""
    with repo._connect() as con:
        art_row = con.execute("SELECT COUNT(*) AS cnt FROM articles").fetchone()
        articles_cnt = int(art_row["cnt"] or 0) if art_row is not None else 0
        edge_row = con.execute("SELECT COUNT(*) AS cnt FROM event_edge_records").fetchone()
        edges_cnt = int(edge_row["cnt"] or 0) if edge_row is not None else 0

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
    return findings


__all__ = [
    "ARTICLES_WARN_ROWS",
    "EDGES_WARN_ROWS",
    "check_storage_growth",
]
