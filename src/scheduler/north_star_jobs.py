"""North Star 追加ジョブ定義ヘルパ (``job_registry.py`` のサイズラチェット回避)。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.scheduler.job_registry import JobDef


def north_star_job_defs() -> list[JobDef]:
    """Step A2 (1C): 独立した毎時被害組織正規化ジョブ定義を返す。"""
    from src.scheduler.job_registry import JobDef

    return [
        JobDef(
            id="victim-record-hourly",
            respects_analysis_window=True,
            enabled=False,  # hourly-upkeep チェーンの段として実行 (単独は既定 OFF)
            kind="bespoke",
            title="被害組織レコード抽出 (毎時)",
            description=(
                "投稿済の被害事案記事に対して Step.VICTIM_RECORD (S 枠) で組織別被害レコードを"
                "抽出し、local_kb で決定論解決して article_victims へ永続化 + C1〜C7 shadow 比較"
                "を記録する (上限 25 件/時・全体締切 300 秒・失敗上限 3 回)。"
            ),
            disable_impact="article_victims の毎時充填と C1〜C7 30 日 shadow 実証が停止する。",
            protection="important",
            schedule_type="interval",
            interval_minutes=60,
            offset_minutes=42,
            max_runtime_minutes=6,
            upkeep=True,
        )
    ]
