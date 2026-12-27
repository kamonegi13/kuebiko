"""Runs / Dashboard React SPA 用 JSON API。

旧 Jinja `/runs`, `/runs/{id}`, `/` を置き換える形で React が consume する。
SSE (`/runs/{id}/stream`) は既存 Jinja router の方をそのまま再利用する
(EventSource で React 側が消費可)。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from src.storage.run_history import RunHistoryRepository

runs_api = APIRouter(prefix="/api/v1/runs", tags=["runs"])
dash_api = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])


def _run_to_dict(run: object) -> dict[str, Any]:
    from src.storage.run_history import RunRecord

    if not isinstance(run, RunRecord):
        return {}
    return {
        "id": run.id,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "pipeline": run.pipeline,
        "dry_run": run.dry_run,
        "triggered_by": run.triggered_by,
        "status": run.status,
        "total_fetched": run.total_fetched,
        "summarized": run.summarized,
        "posted": run.posted,
        "marked_read": run.marked_read,
        "error_count": run.error_count,
        "note": run.note,
        "log_line_count": run.log_line_count,
        "log_truncated": bool(run.log_truncated),
    }


# ---------- /api/v1/runs ----------


@runs_api.get("/{run_id}")
def get_run(request: Request, run_id: int) -> dict[str, Any]:
    """1 run の status + meta。"""
    repo: RunHistoryRepository = request.app.state.repo
    run = repo.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"実行 {run_id} が見つかりません")
    return _run_to_dict(run)


@runs_api.get("/{run_id}/log")
def get_run_log(
    request: Request,
    run_id: int,
    from_seq: int = 0,
) -> dict[str, Any]:
    """既存 log 行を一括取得 (SSE 接続前の initial state 用)。"""
    repo: RunHistoryRepository = request.app.state.repo
    run = repo.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"実行 {run_id} が見つかりません")
    lines = repo.get_log_lines(run_id, from_seq=from_seq)
    return {
        "run_id": run_id,
        "status": run.status,
        "lines": [
            {"seq": ln.seq, "ts": ln.ts.isoformat(), "stream": ln.stream, "line": ln.line}
            for ln in lines
        ],
    }


# ---------- /api/v1/dashboard ----------


@dash_api.get("/summary")
def dashboard_summary(request: Request, days: int = 7) -> dict[str, Any]:
    """ダッシュボード集計 (直近 N 日)。"""
    days = max(1, min(days, 90))
    repo: RunHistoryRepository = request.app.state.repo
    daily = repo.daily_post_counts(days=days)
    # importance 分布は **サイバー脅威カテゴリのみ** (geopolitical 等の戦略 importance を
    # 混ぜず脅威トリアージの分布を表す。dashboard の importance_mix widget が消費)。
    importance = repo.importance_breakdown(days=days, cyber_only=True)
    failure_rate = repo.extract_failure_rate(days=days)
    # 切り株率 (2026-07-27): 全文取得失敗→feed 抜粋 fallback の割合 (無音失敗の可視化)。
    stump_rate = repo.stump_body_rate(days=days)
    recent = repo.list_runs(limit=10)
    # readonly instance では scheduler が None (Phase Diamond verify-mobile 設計)
    scheduler = request.app.state.scheduler
    next_run = scheduler.next_run_at() if scheduler is not None else None
    db_stats = repo.db_stats()
    return {
        "days": days,
        "summary": {
            "total_runs": len(recent),
            "posted_total": sum(c for _, c in daily),
            "extract_failure_rate": failure_rate,
            "stump_body_rate": stump_rate,
            "importance": importance,
            "daily_posts": [list(p) for p in daily],
        },
        "recent_runs": [_run_to_dict(r) for r in recent],
        "next_run_at": next_run.isoformat() if next_run else None,
        "db_stats": db_stats,
    }
