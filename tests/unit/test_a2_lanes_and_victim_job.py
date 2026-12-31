"""Step A2 (1B 単一関数レーン分類・1C 独立 victim-record-hourly ジョブ) の単体テスト。"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.cti.kev_observation_store import record_observations
from src.cti.lane_persistence import (
    recompute_and_save_article_lanes,
    recompute_lanes_for_cves,
    recompute_unclassified_recent_lanes,
)
from src.cti.victim_record import Victim, VictimRecord, is_harm_confirmed_fields
from src.ops.monitors.queue import check_queue
from src.storage.article_victims_store import list_article_victims
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.ui.services.victim_record_job import (
    pending_victim_record_articles,
    record_ransomware_victim,
    run_victim_record_hourly,
)


def _seed_article(
    repo: RunHistoryRepository,
    *,
    article_id: str,
    title: str,
    category: str = "breach",
    importance: str = "high",
    posted_channel: str | None = "alert",
    victim_country_iso: str | None = "JP",
    feed_title: str = "TestFeed",
    created_at: datetime | None = None,
) -> None:
    now = created_at or datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            title=title,
            url=f"https://example.com/{article_id}",
            feed_title=feed_title,
            importance=importance,
            category=category,
            status="posted",
            posted_channel=posted_channel,
            victim_country_iso=victim_country_iso,
            published_at=now,
            created_at=now,
        )
    )


class TestLanePersistenceSingleSSoT:
    def test_recompute_reads_full_db_inputs_including_kev_and_pir(self, tmp_path: Path) -> None:
        repo = RunHistoryRepository(tmp_path / "lanes.db")
        now = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
        _seed_article(
            repo,
            article_id="art-kev",
            title="Critical CVE-2026-99999 exploited in Taiwan Strait telecoms",
            category="vuln",
            victim_country_iso="TW",
            created_at=now,
        )
        repo.add_article_entities("art-kev", [("cve", "CVE-2026-99999"), ("pir", "pir_01")])
        record_observations(repo, [("CVE-2026-99999", date(2026, 12, 30))], observed_at=now)

        updated = recompute_and_save_article_lanes(repo, ["art-kev"])
        assert updated == 1

        with repo._connect() as conn:
            row = conn.execute(
                "SELECT lanes_json, theatre FROM articles WHERE article_id = 'art-kev'"
            ).fetchone()
        assert row is not None
        parsed = json.loads(str(row["lanes_json"]))
        assert "A2" in parsed["lanes"]
        assert "B" in parsed["lanes"]
        assert row["theatre"] == "taiwan_strait"

        # 未分類補完 + KEV CVE 連動再計算も正常動作
        assert recompute_lanes_for_cves(repo, ["CVE-2026-99999"]) == 1
        assert recompute_unclassified_recent_lanes(repo, now=now) == 0


class TestVictimRecordHourlyJob:
    def test_ransomware_deterministic_write_skips_llm_queue(self, tmp_path: Path) -> None:
        repo = RunHistoryRepository(tmp_path / "rw.db")
        now = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
        _seed_article(
            repo,
            article_id="rw-1",
            title="LockBit claims Example Corp",
            category="breach",
            feed_title="ransomware.live",
            created_at=now,
        )
        saved = record_ransomware_victim(
            repo, article_id="rw-1", victim_name="Example Corp", country_iso="JP", now=now
        )
        assert saved == 1
        rows = list_article_victims(repo, "rw-1")
        assert len(rows) == 1
        assert rows[0].confirmation == "claimed_only"
        # checked_at 済みなので毎時 LLM キューに入らない
        assert pending_victim_record_articles(repo, now=now) == []

    @pytest.mark.asyncio
    async def test_zero_victim_marks_checked_and_failures_stop_at_attempt_cap(
        self, tmp_path: Path
    ) -> None:
        repo = RunHistoryRepository(tmp_path / "vr.db")
        now = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
        _seed_article(repo, article_id="ok-victim", title="Acme breach confirmed", created_at=now)
        _seed_article(
            repo,
            article_id="zero-victim",
            title="Malware analysis without named victim",
            category="malware",
            created_at=now - timedelta(minutes=1),
        )
        _seed_article(
            repo,
            article_id="no-victim-scope",
            title="No victim scope article",
            created_at=now - timedelta(minutes=2),
        )
        with repo._connect() as conn:
            conn.execute(
                "INSERT INTO article_severity_axes "
                "(article_id, scope, impact, confirmation, magnitude, exploitation, actor, "
                " target, model, created_at) "
                "VALUES ('no-victim-scope', 'no_victim', 'none', 'none', 'unknown', 'none', "
                " 'unknown', 'none', 'm', ?)",
                (now.isoformat(),),
            )

        class _FakeLLM:
            model = "kuebiko-sft:s27det28c"

            async def generate_structured(
                self, prompt: str, schema: Any, **kwargs: Any
            ) -> VictimRecord:
                if "Acme breach" in prompt:
                    return VictimRecord(
                        victims=[
                            Victim(
                                name="Acme",
                                role="subject",
                                impact="data_exposure",
                                confirmation="confirmed",
                                count_scope="none",
                                size="unknown",
                                access_confirmed=True,
                                country="JP",
                                sector="it",
                            )
                        ],
                        reason="ok",
                    )
                return VictimRecord(victims=[], reason="no victim")

        out = await run_victim_record_hourly(repo=repo, llm=_FakeLLM(), now=now)
        assert out.status == "ok"
        assert out.counts["processed"] == 2
        assert out.counts["zero_victim"] == 1
        assert len(list_article_victims(repo, "ok-victim")) == 1
        assert list_article_victims(repo, "zero-victim") == []
        # 0-victim も checked_at が入り、no_victim も対象外なので次回キューは空 (無限ループなし!)
        assert pending_victim_record_articles(repo, now=now) == []

        # 失敗記事は 3 回で自動スキップ & 全失敗時は failed 返却 (無音化しない)
        _seed_article(repo, article_id="bad-1", title="Failing breach", created_at=now)

        class _BrokenLLM:
            model = "kuebiko-sft:s27det28c"

            async def generate_structured(self, *args: Any, **kwargs: Any) -> Any:
                raise TimeoutError("ollama timeout")

        for _ in range(3):
            res = await run_victim_record_hourly(repo=repo, llm=_BrokenLLM(), now=now)
            assert res.status == "failed"
        assert pending_victim_record_articles(repo, now=now) == []

    def test_backlog_monitor_warns_when_25_stale_articles_wait(self, tmp_path: Path) -> None:
        repo = RunHistoryRepository(tmp_path / "bg.db")
        now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
        old = now - timedelta(hours=5)
        for i in range(25):
            _seed_article(repo, article_id=f"stale-{i}", title=f"Breach {i}", created_at=old)
        keys = {f.key for f in check_queue(repo, now)}
        assert "queue.victim_record_backlog" in keys

    def test_unified_harm_confirmed_rule(self) -> None:
        assert is_harm_confirmed_fields(
            access_confirmed=True, confirmation="possible", impact="unknown"
        )
        assert is_harm_confirmed_fields(
            access_confirmed=False, confirmation="confirmed", impact="data_exposure"
        )
        assert not is_harm_confirmed_fields(
            access_confirmed=False, confirmation="claimed_only", impact="data_exposure"
        )
