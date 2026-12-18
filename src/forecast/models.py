"""Phase 4: forecasting のデータモデル。

- ``ForecastIndicatorRecord``: 監視指標 (日次バースト検出 burst.py が記録する)。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# 指標の対象軸。article_entities の entity_type または articles.socio_political_intent。
# sector / country (I&W 日次バースト検出、burst.py) は victim_sector_canonical /
# victim_country_iso 由来。
ForecastScope = Literal["actor", "intent", "cve", "malware_family", "sector", "country"]


class ForecastIndicatorRecord(BaseModel):
    """FC2: ある期間に「来週警戒すべき」と判定した監視指標 1 件。

    spike 分析から決定的に導出し (period_start)、次期間に同 target の活動が実際に
    継続/上昇したかを検証 (verified_at / hit / observed_count) する accountability ループ。
    (period_type, period_start, scope, target_value) で一意。
    """

    model_config = ConfigDict(frozen=True, extra="ignore")

    id: int | None = None
    period_type: str  # 'weekly' / 'monthly'
    period_start: datetime
    scope: ForecastScope
    target_value: str  # actor id / intent / CVE / malware family
    direction: str  # 'rising' (spike) / 'watch'
    z_score: float = 0.0  # 予測時点の spike z-score
    baseline_avg: float = 0.0  # 予測時点の baseline 平均活動
    latest_count: int = 0  # 予測時点の直近週活動
    rationale: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # ----- 検証 (次期間に埋まる) -----
    verified_at: datetime | None = None
    hit: bool | None = None  # None=未検証、True=活動継続/上昇、False=沈静化
    observed_count: int = 0  # 検証窓での実活動件数
