"""Phase 1-07: 自律監視 4 モニター単体テスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.ops.finding_runner import MONITORS
from src.ops.monitors.pir_lifecycle import check_pir_lifecycle
from src.ops.monitors.recall_audit import check_recall_audit
from src.ops.monitors.source_sn import check_source_sn
from src.ops.monitors.storage_growth import check_storage_growth
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord


def _seed_articles(repo: RunHistoryRepository, now: datetime, count: int) -> int:
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
    )
    for i in range(count):
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id=f"art-{i}",
                title=f"Article {i}",
                url=f"https://example.com/{i}",
                feed_title="NoisyFeed" if i < 25 else "GoodFeed",
                importance="high" if i >= 25 else "low",
                category="news",
                status="posted",
                posted_channel="alert" if i >= 25 else None,
                created_at=now,
            )
        )
    return run_id


def test_four_new_monitors_registered() -> None:
    names = {m.name for m in MONITORS}
    assert {"recall_audit", "pir_lifecycle", "source_sn", "storage_growth"} <= names


def test_recall_audit_detects_uncollected_and_undelivered_kev(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "rec.db")
    now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-k1",
            title="CVE-2026-11111",
            url="https://example.com/k1",
            feed_title="F",
            importance="medium",
            category="vuln",
            status="posted",
            posted_channel="watch",
            created_at=now,
        )
    )
    repo.add_article_entities("art-k1", [("cve", "CVE-2026-11111")])
    from datetime import date

    from src.cti.kev_observation_store import record_observations

    record_observations(
        repo,
        [("CVE-2026-11111", date(2026, 12, 30)), ("CVE-2026-22222", date(2026, 12, 30))],
        observed_at=now,
    )

    findings = check_recall_audit(repo, now)
    assert findings is not None
    keys = {f.key for f in findings}
    assert "recall.kev_uncollected" in keys
    assert "recall.kev_undelivered" in keys


def test_pir_lifecycle_flags_broad_duplicate_and_stale_zero_high(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "pir_lc.db")
    now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
    _seed_articles(repo, now, 60)
    # pir_a & pir_b both match 15 low-importance articles (25% > 15%, Jaccard=1.0, high=0)
    for i in range(15):
        repo.add_article_entities(f"art-{i}", [("pir", "pir_a"), ("pir", "pir_b")])

    findings = check_pir_lifecycle(repo, now)
    assert findings is not None
    keys = {f.key for f in findings}
    assert "pir.too_broad:pir_a" in keys
    assert "pir.duplicate_overlap:pir_a__pir_b" in keys
    assert "pir.stale_zero_high:pir_a" in keys


def test_source_sn_flags_only_zero_useful_noisy_feed(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "sn.db")
    now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
    _seed_articles(repo, now, 50)

    findings = check_source_sn(repo, now)
    assert findings is not None
    assert len(findings) == 1
    assert findings[0].detail["feed_title"] == "NoisyFeed"


def test_storage_growth_detects_stale_rehearsal_and_passes_fresh(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "st.db")
    now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
    rehearsal_file = tmp_path / "rehearsal_ok.json"

    # 不在時は warn
    f_missing = check_storage_growth(repo, now, rehearsal_ok_path=rehearsal_file)
    assert f_missing is not None
    assert any(f.key == "storage.rehearsal_stale" for f in f_missing)

    # 50 日前も warn
    old_ts = int((now - timedelta(days=50)).timestamp())
    rehearsal_file.write_text(json.dumps({"ts_epoch": old_ts}), encoding="utf-8")
    f_old = check_storage_growth(repo, now, rehearsal_ok_path=rehearsal_file)
    assert f_old is not None
    assert any(f.key == "storage.rehearsal_stale" for f in f_old)

    # 1 日前なら健全
    fresh_ts = int((now - timedelta(days=1)).timestamp())
    rehearsal_file.write_text(json.dumps({"ts_epoch": fresh_ts}), encoding="utf-8")
    f_ok = check_storage_growth(repo, now, rehearsal_ok_path=rehearsal_file)
    assert f_ok == []
