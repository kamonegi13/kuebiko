"""JB-11: src.ops.monitors.delivery の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.ops.finding_runner import MONITORS
from src.ops.monitors.delivery import CONCENTRATION_MIN_N, check_delivery
from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository


def _seed_channel(
    repo: RunHistoryRepository,
    run_id: int,
    *,
    channel: str,
    feed_counts: dict[str, int],
    now: datetime,
) -> None:
    idx = 0
    for feed, count in feed_counts.items():
        for _ in range(count):
            idx += 1
            repo.add_article(
                ArticleRecord(
                    run_id=run_id,
                    article_id=f"{channel}-{idx}",
                    title=f"Article {idx}",
                    url=f"https://example.test/{channel}/{idx}",
                    feed_title=feed,
                    status="posted",
                    posted_channel=channel,
                    created_at=now - timedelta(days=1),
                )
            )


def test_concentration_over_half_is_reported(tmp_path: Path) -> None:
    now = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
    repo = RunHistoryRepository(db_path=tmp_path / "delivery.db")
    run_id = repo.start_run(RunRecord(started_at=now, pipeline="rss", dry_run=False))

    # alert: 60 件中 40 件 (66.7%) が FeedA -> 報告対象
    _seed_channel(repo, run_id, channel="alert", feed_counts={"FeedA": 40, "FeedB": 20}, now=now)
    # japan_watch: 60 件中 30 件 (50.0%、超過せず) -> 対象外
    _seed_channel(
        repo, run_id, channel="japan_watch", feed_counts={"FeedA": 30, "FeedB": 30}, now=now
    )
    # watch: 対象チャンネル外 -> 対象外
    _seed_channel(repo, run_id, channel="watch", feed_counts={"FeedA": 80}, now=now)

    findings = check_delivery(repo, now)
    assert [f.key for f in findings] == ["delivery.concentration:alert"]
    f = findings[0]
    assert f.severity == "info"
    assert f.detail["share_pct"] == 66.7
    assert f.detail["n"] == 60
    assert any(m.name == "delivery" for m in MONITORS)


def test_concentration_skips_when_under_min_n(tmp_path: Path) -> None:
    now = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
    repo = RunHistoryRepository(db_path=tmp_path / "small.db")
    run_id = repo.start_run(RunRecord(started_at=now, pipeline="rss", dry_run=False))
    _seed_channel(
        repo, run_id, channel="alert", feed_counts={"FeedA": CONCENTRATION_MIN_N - 1}, now=now
    )
    assert check_delivery(repo, now) == []
