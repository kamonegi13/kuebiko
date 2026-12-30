"""prompt_budget_log の永続化・集計 mixin (WF-1-01b)。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from src.storage.repo_base import RunHistoryRepositoryBase
from src.tools.text_budget import CallOutcome, InputBudget


class PromptBudgetMixin(RunHistoryRepositoryBase):
    """プロンプト入力予算・出力切断ログ (prompt_budget_log) の読み書き。"""

    def insert_prompt_budget(
        self,
        budget: InputBudget | None,
        outcome: CallOutcome,
        *,
        ts: str | None = None,
    ) -> None:
        """1 回の LLM 呼出の予算統計 (任意) と実行結果を記録する (budget=None は統計 6 列 NULL)。"""
        now_iso = ts or datetime.now(UTC).isoformat()
        step = outcome.step or (budget.step if budget is not None else "")
        params = (
            now_iso,
            outcome.call_id,
            step,
            outcome.prompt_sha,
            outcome.prompt_ref,
            None if budget is None else budget.total_items,
            None if budget is None else budget.included_items,
            None if budget is None else budget.omitted_items,
            None if budget is None else budget.original_chars,
            None if budget is None else budget.emitted_chars,
            None if budget is None else budget.truncated_items,
            1 if outcome.hit_output_cap else 0,
            1 if outcome.salvage_used else 0,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO prompt_budget_log (
                    ts, call_id, step, prompt_sha, prompt_ref,
                    total_items, included_items, omitted_items,
                    original_chars, emitted_chars, truncated_items,
                    hit_output_cap, salvage_used
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                params,
            )
            conn.commit()

    def prompt_budget_total_count(self) -> int:
        """prompt_budget_log の総行数を返す (初回起動時の空判定用)。"""
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM prompt_budget_log").fetchone()
        return int(row["cnt"]) if row is not None else 0

    def prompt_budget_counts_since(self, since_by_step: dict[str, str]) -> dict[str, int]:
        """各 step について指定 ISO 時刻以降の記録件数を返す。"""
        if not since_by_step:
            return {}
        out: dict[str, int] = {}
        with self._connect() as conn:
            for step, since_iso in since_by_step.items():
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM prompt_budget_log WHERE step = ? AND ts >= ?",
                    (step, since_iso),
                ).fetchone()
                out[step] = int(row["cnt"]) if row is not None else 0
        return out

    def list_recent_prompt_budget(
        self, *, step: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """最新の prompt_budget_log 行を新しい順で返す。"""
        with self._connect() as conn:
            if step:
                rows = conn.execute(
                    "SELECT * FROM prompt_budget_log WHERE step = ? ORDER BY id DESC LIMIT ?",
                    (step, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM prompt_budget_log ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]
