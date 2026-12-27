"""repo_knowledge 集計メソッドの単体テスト (DA-23)。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository


def test_dashboard_counts_exclude_duplicates(tmp_path: Path) -> None:
    """分析用に残した重複記事 (duplicate_of 非 NULL) はダッシュボード投稿件数から除く (DA-23)。"""
    repo = RunHistoryRepository(db_path=tmp_path / "counts.db")
    now = datetime.now(UTC)
    run_id = repo.start_run(RunRecord(pipeline="rss", started_at=now, dry_run=False))

    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-primary",
            title="Primary",
            url="https://example.test/primary",
            feed_title="Feed",
            status="posted",
            importance="high",
            category="vulnerability",
            created_at=now,
            duplicate_of=None,
        )
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-dup",
            title="Duplicate kept for analysis",
            url="https://example.test/dup",
            feed_title="Feed",
            status="posted",
            importance="high",
            category="vulnerability",
            created_at=now,
            duplicate_of="art-primary",
        )
    )

    daily = repo.daily_post_counts(days=7)
    breakdown = repo.importance_breakdown(days=7)

    assert sum(cnt for _, cnt in daily) == 1
    assert breakdown == {"high": 1}
