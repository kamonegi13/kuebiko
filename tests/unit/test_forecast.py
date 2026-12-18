"""Phase 4 (将来予測): analytics / storage / service のテスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.forecast import analytics
from src.forecast.models import ForecastIndicatorRecord
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord

# ======================= analytics (pure) =======================


class TestBucketWeekly:
    def test_buckets_into_weeks_oldest_first(self) -> None:
        now = datetime(2026, 6, 8, 12, 0, tzinfo=UTC)  # 月曜
        times = [
            now - timedelta(days=1),  # 直近週
            now - timedelta(days=2),  # 直近週
            now - timedelta(days=8),  # 1 週前
            now - timedelta(days=20),  # 2-3 週前
        ]
        weekly = analytics.bucket_weekly(times, weeks=4, now=now)
        assert len(weekly) == 4
        assert weekly[-1] == 2  # 直近週に 2 件
        assert sum(weekly) == 4

    def test_ignores_future_and_out_of_window(self) -> None:
        now = datetime(2026, 6, 8, tzinfo=UTC)
        times = [now + timedelta(days=1), now - timedelta(days=400)]
        assert analytics.bucket_weekly(times, weeks=4, now=now) == [0, 0, 0, 0]


class TestBucketDaily:
    def test_buckets_into_days_oldest_first_with_today_last(self) -> None:
        now = datetime(2026, 6, 8, 15, 0, tzinfo=UTC)
        times = [
            now - timedelta(hours=2),  # 当日
            now - timedelta(hours=5),  # 当日
            now - timedelta(days=1),  # 前日
            now - timedelta(days=10),  # 窓内 (10 日前)
        ]
        daily = analytics.bucket_daily(times, days=28, now=now)
        assert len(daily) == 28
        assert daily[-1] == 2  # 当日に 2 件
        assert daily[-2] == 1  # 前日に 1 件
        assert sum(daily) == 4

    def test_ignores_future_and_out_of_window(self) -> None:
        now = datetime(2026, 6, 8, tzinfo=UTC)
        times = [now + timedelta(hours=1), now - timedelta(days=40)]
        assert analytics.bucket_daily(times, days=28, now=now) == [0] * 28

    def test_empty_times_returns_zero_series(self) -> None:
        now = datetime(2026, 6, 8, tzinfo=UTC)
        assert analytics.bucket_daily([], days=28, now=now) == [0] * 28

    def test_zero_days_returns_empty_series(self) -> None:
        now = datetime(2026, 6, 8, tzinfo=UTC)
        assert analytics.bucket_daily([now], days=0, now=now) == []


class TestSpikeScore:
    def test_variance_aware_spike(self) -> None:
        # baseline が安定して低い (1,1,1,1) → 直近 8 は明確な spike
        z, is_spike = analytics.spike_score([1, 1, 1, 1, 8])
        assert is_spike
        assert z > 2.0

    def test_no_spike_within_variance(self) -> None:
        # 元々ばらつく系列 (0,8,0,8) で直近 6 は通常変動内 → spike にしない
        _, is_spike = analytics.spike_score([0, 8, 0, 8, 6])
        assert not is_spike

    def test_new_entity_spike(self) -> None:
        # baseline 全 0、直近に複数出現 → spike
        _, is_spike = analytics.spike_score([0, 0, 0, 0, 5])
        assert is_spike

    def test_below_min_count_not_spike(self) -> None:
        _, is_spike = analytics.spike_score([0, 0, 0, 0, 1])
        assert not is_spike


# ======================= storage + service =======================


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "forecast.db")


def _seed_actor(
    repo: RunHistoryRepository,
    *,
    article_id: str,
    actor: str,
    when: datetime,
    intent: str | None = None,
) -> None:
    rid = repo.start_run(RunRecord(started_at=when, pipeline="x", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=rid,
            article_id=article_id,
            title="t",
            url=f"https://e/{article_id}",
            status="posted",
            socio_political_intent=intent,
            created_at=when,
        )
    )
    repo.add_article_entities(article_id, [("actor", actor)], when=when)


class TestEventTimes:
    def test_entity_event_times(self, repo: RunHistoryRepository) -> None:
        now = datetime.now(UTC)
        _seed_actor(repo, article_id="a1", actor="lazarus", when=now)
        _seed_actor(repo, article_id="a2", actor="lazarus", when=now - timedelta(days=10))
        _seed_actor(repo, article_id="a3", actor="apt41", when=now)
        times = repo.entity_event_times("actor", since=now - timedelta(days=30))
        assert len(times["lazarus"]) == 2
        assert len(times["apt41"]) == 1


class TestForecastIndicatorCrud:
    def test_upsert_and_list(self, repo: RunHistoryRepository) -> None:
        now = datetime.now(UTC)
        rec = ForecastIndicatorRecord(
            period_type="weekly",
            period_start=now,
            scope="actor",
            target_value="lazarus",
            direction="rising",
            z_score=3.2,
            baseline_avg=1.0,
            latest_count=5,
        )
        iid = repo.upsert_forecast_indicator(rec)
        assert iid >= 1
        items = repo.list_forecast_indicators(period_type="weekly")
        assert len(items) == 1
        assert items[0].target_value == "lazarus"
        assert items[0].hit is None

    def test_upsert_preserves_verification(self, repo: RunHistoryRepository) -> None:
        now = datetime.now(UTC)
        rec = ForecastIndicatorRecord(
            period_type="weekly",
            period_start=now,
            scope="actor",
            target_value="lazarus",
            direction="rising",
            baseline_avg=1.0,
        )
        iid = repo.upsert_forecast_indicator(rec)
        repo.mark_forecast_indicator_verified(iid, hit=True, observed_count=4)
        # 再 snapshot (z_score 更新) しても検証結果は保持
        repo.upsert_forecast_indicator(rec.model_copy(update={"z_score": 9.9}))
        items = repo.list_forecast_indicators(period_type="weekly")
        assert items[0].hit is True
        assert items[0].z_score == pytest.approx(9.9)


class TestFC1PreviousSynthesis:
    def test_loads_prior_period_only(self, repo: RunHistoryRepository) -> None:
        from src.storage.run_history import StatusSynthesisRecord
        from src.synthesis.generator import _load_previous_synthesis

        now = datetime.now(UTC)
        prev_start = now - timedelta(weeks=1)
        for start, hl in [(prev_start, "前期総括"), (now, "今期総括")]:
            repo.upsert_status_synthesis(
                StatusSynthesisRecord(
                    period_type="weekly",
                    period_start=start,
                    period_end=start,
                    headline=hl,
                    weight_section="w",
                    chain_section="c",
                    cog_section=f"cog-{hl}",
                    spillover_section="s",
                    pir_section="p",
                    axes_evidence="{}",
                )
            )
        prev = _load_previous_synthesis(period_type="weekly", before=now, db_path=repo._db_path)
        assert prev is not None
        assert prev["headline"] == "前期総括"  # 今期は before 条件で除外される

    def test_none_when_no_prior(self, repo: RunHistoryRepository) -> None:
        from src.synthesis.generator import _load_previous_synthesis

        assert (
            _load_previous_synthesis(
                period_type="weekly", before=datetime.now(UTC), db_path=repo._db_path
            )
            is None
        )


class TestForecastPirAnnotation:
    """④ forecast の PIR 連携 (matched_pir_ids + PIR 該当 spike 優先)。"""

    def test_match_pirs_for_value_bidirectional(self) -> None:
        from src.forecast.service import _match_pirs_for_value

        names = [("pir_dprk", "lazarus"), ("pir_cn", "volt typhoon")]
        # PIR "lazarus" ⊆ value "Lazarus Group"
        assert _match_pirs_for_value("Lazarus Group", names) == ["pir_dprk"]
        # 完全一致
        assert _match_pirs_for_value("Volt Typhoon", names) == ["pir_cn"]
        # 部分語誤爆なし ("gru" は "Grumman" の語境界に無い)
        assert _match_pirs_for_value("Grumman", [("p", "gru")]) == []
        assert _match_pirs_for_value("unrelated", names) == []
