"""M13 content.gate_silent 監視のテスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.content_gates.record import FAILED_EVENT
from src.ops.monitors.content_gates import (
    MIN_FAILURES,
    MIN_GENERATIONS,
    check_content_gates,
)
from src.storage.run_history import RunHistoryRepository


def _seed_usage(
    repo: RunHistoryRepository,
    *,
    step: str,
    count: int,
    ts: datetime,
) -> None:
    with repo._connect() as conn:
        conn.executemany(
            "INSERT INTO llm_usage (ts, provider, model, step) VALUES (?, 'ollama', 'm', ?)",
            [(ts.isoformat(), step) for _ in range(count)],
        )


def test_content_gate_silent_emits_info_when_threshold_met(tmp_path: Path) -> None:
    """7 日で生成 >= 100 件かつ失敗 >= 10 件の検査器に content.gate_silent (info) が出る。"""
    repo = RunHistoryRepository(db_path=tmp_path / "cg.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    recent = now - timedelta(hours=2)

    _seed_usage(repo, step="article_summary", count=MIN_GENERATIONS, ts=recent)
    repo.record_shadow_events(
        [
            (
                FAILED_EVENT,
                recent.isoformat(),
                json.dumps({"check": "summary_title_loop", "error_type": "RuntimeError"}),
            )
            for _ in range(MIN_FAILURES)
        ]
    )

    findings = check_content_gates(repo, now)
    assert findings is not None
    assert len(findings) == 1
    assert findings[0].key == "content.gate_silent:summary_title_loop"
    assert findings[0].severity == "info"
    assert findings[0].detail["failures"] == MIN_FAILURES
    assert findings[0].detail["generations"] == MIN_GENERATIONS


def test_content_gate_silent_skips_below_generation_or_failure_threshold(tmp_path: Path) -> None:
    """生成 99 件または失敗 9 件では所見を出さない。"""
    repo = RunHistoryRepository(db_path=tmp_path / "cg2.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    recent = now - timedelta(hours=2)

    _seed_usage(repo, step="article_summary", count=MIN_GENERATIONS - 1, ts=recent)
    repo.record_shadow_events(
        [
            (
                FAILED_EVENT,
                recent.isoformat(),
                json.dumps({"check": "summary_title_loop", "error_type": "RuntimeError"}),
            )
            for _ in range(MIN_FAILURES)
        ]
    )
    assert check_content_gates(repo, now) == []
