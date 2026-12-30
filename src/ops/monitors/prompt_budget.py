"""プロンプト予算記録 (prompt_budget_log) の健全性監視 (M3 Monitor / WF-1-01b)。

監視対象は WF-1-05a で budget_scope 接続済みの非プローブ 10 ステップのみに限定し、
ステップのジョブ周期（毎時=6h / 日次=36h / 週次=240h）に合わせて記録 0 件を検知する。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from src.ops.findings import Finding

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

#: WF-1-05a で budget_scope を接続する非プローブ 10 ステップと周期ごとの監視窓 (時間)。
#: WF-1-04 (EnvelopeSpec) より先に動くため、本モジュールが独立して所有する (B-1 / Minor #4)。
MONITORED_BUDGET_STEPS: dict[str, int] = {
    "triage": 6,
    "article_summary": 6,
    "article_translate": 6,
    "judgment_classify": 6,
    "ioc_llm_verify": 6,
    "event_news": 6,
    "synthesis_analysis": 6,
    "pir_spotlight": 36,
    "pir_daily_focus": 36,
    "digest_deep_dive": 240,
}


def check_prompt_budget_health(
    repo: RunHistoryRepository,
    now: datetime,
) -> list[Finding] | None:
    """接続済み 10 ステップの prompt_budget_log 記録途絶を検知する。

    - DB 読み取り失敗時は ``None`` (既存所見を維持)
    - テーブルが完全に空 (初回配備前・記録機能未稼働) の間は空リストを返し誤報しない
    """
    now_utc = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
    try:
        total = repo.prompt_budget_total_count()
        if total == 0:
            return []
        since_map = {
            step: (now_utc - timedelta(hours=hours)).isoformat()
            for step, hours in MONITORED_BUDGET_STEPS.items()
        }
        counts = repo.prompt_budget_counts_since(since_map)
    except Exception:  # noqa: BLE001 — DB 未到達時は判定保留
        return None

    findings: list[Finding] = []
    for step, hours in MONITORED_BUDGET_STEPS.items():
        if counts.get(step, 0) == 0:
            findings.append(
                Finding(
                    key=f"prompt_budget.missing:{step}",
                    severity="warn",
                    title=f"prompt_budget_log の記録が途絶 ({step}: 直近 {hours}h で 0 件)",
                    detail={"step": step, "window_hours": hours, "count": 0},
                )
            )
    return findings
