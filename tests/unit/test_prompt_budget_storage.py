"""WF-1-01b: prompt_budget_log スキーマ・CRUD・M3 監視の単体テスト。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.ops.monitors.prompt_budget import MONITORED_BUDGET_STEPS, check_prompt_budget_health
from src.storage.run_history import RunHistoryRepository
from src.tools.text_budget import CallOutcome, InputBudget


def test_prompt_budget_insert_with_budget_and_without_budget(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "pb.db")

    # call_id 列が llm_usage / generation_inputs に移行されていること
    con = sqlite3.connect(repo.db_path)
    try:
        for table in ("llm_usage", "generation_inputs"):
            cols = {str(r[1]) for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
            assert "call_id" in cols
    finally:
        con.close()

    budget = InputBudget(
        step="event_news",
        total_items=12,
        included_items=8,
        omitted_items=4,
        original_chars=15000,
        emitted_chars=9000,
        truncated_items=2,
    )
    repo.insert_prompt_budget(
        budget,
        CallOutcome(
            call_id="c-1",
            step="event_news",
            prompt_sha="sha1",
            prompt_ref="inline:event_news",
            hit_output_cap=True,
            salvage_used=False,
        ),
    )
    # budget=None (scope 未接続ステップ) でも入力統計 6 列 NULL で 1 行記録される (B-1 / R-1)
    repo.insert_prompt_budget(
        None,
        CallOutcome(
            call_id="c-2",
            step="event_kind",
            prompt_sha="sha2",
            prompt_ref="inline:event_kind",
            hit_output_cap=False,
            salvage_used=True,
        ),
    )

    rows = repo.list_recent_prompt_budget(limit=10)
    assert len(rows) == 2
    by_id = {r["call_id"]: r for r in rows}
    assert by_id["c-1"]["total_items"] == 12
    assert by_id["c-1"]["hit_output_cap"] == 1
    assert by_id["c-1"]["salvage_used"] == 0
    assert by_id["c-2"]["step"] == "event_kind"
    assert by_id["c-2"]["total_items"] is None
    assert by_id["c-2"]["emitted_chars"] is None
    assert by_id["c-2"]["salvage_used"] == 1


def test_prompt_budget_health_monitor_respects_empty_and_cadence(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "pb_mon.db")
    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)

    # 初回配備前の空テーブルでは誤報しない
    assert check_prompt_budget_health(repo, now) == []

    # 全 10 ステップへ 1 時間前の記録を入れれば所見 0 件
    ts = (now - timedelta(hours=1)).isoformat()
    for step in MONITORED_BUDGET_STEPS:
        repo.insert_prompt_budget(
            None,
            CallOutcome(call_id=f"id-{step}", step=step, prompt_sha="s", prompt_ref="r"),
            ts=ts,
        )
    assert check_prompt_budget_health(repo, now) == []

    # 8 時間進めると毎時ステップ (窓 6h) だけが欠落として検知され、日次 (36h)・週次 (240h) は健全
    later = now + timedelta(hours=8)
    findings = check_prompt_budget_health(repo, later)
    assert findings is not None
    keys = {f.key for f in findings}
    assert "prompt_budget.missing:triage" in keys
    assert "prompt_budget.missing:judgment_classify" in keys
    assert "prompt_budget.missing:pir_spotlight" not in keys
    assert "prompt_budget.missing:digest_deep_dive" not in keys
