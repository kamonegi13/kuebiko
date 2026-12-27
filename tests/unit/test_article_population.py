"""記事の母集団ヘルパ (src/storage/article_population.py) の単体テスト (M9)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.storage.article_population import population, representative_row_sql
from src.storage.records import ArticleRecord, ArticleStatus, RunRecord
from src.storage.run_history import RunHistoryRepository


def _insert_article(
    repo: RunHistoryRepository,
    *,
    run_id: int,
    article_id: str,
    created_at: datetime,
    published_at: datetime | None = None,
    status: ArticleStatus = "posted",
    duplicate_of: str | None = None,
    analysis_only: str | None = None,
    importance: str = "medium",
) -> None:
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            title=f"Title {article_id}",
            url=f"https://example.test/{article_id}",
            feed_title="Feed",
            status=status,
            importance=importance,
            category="vulnerability",
            created_at=created_at,
            published_at=published_at,
            duplicate_of=duplicate_of,
            analysis_only=analysis_only,
        )
    )


def test_backfilled_article_falls_outside_recent_event_window(tmp_path: Path) -> None:
    """公開時刻が古いバックフィル記事は、取込時刻が新しくても直近の事象時刻窓に入らない。"""
    repo = RunHistoryRepository(db_path=tmp_path / "pop.db")
    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    run_id = repo.start_run(RunRecord(pipeline="rss", started_at=now, dry_run=False))
    recent_since = now - timedelta(days=7)

    # 30 日前公開・今日取込のバックフィル記事
    _insert_article(
        repo,
        run_id=run_id,
        article_id="art-backfilled",
        created_at=now - timedelta(hours=1),
        published_at=now - timedelta(days=30),
    )
    # 2 日前公開・今日取込の通常記事
    _insert_article(
        repo,
        run_id=run_id,
        article_id="art-recent",
        created_at=now - timedelta(hours=1),
        published_at=now - timedelta(days=2),
    )

    event_pop = population(since=recent_since, until=now, anchor="event")
    ingest_pop = population(since=recent_since, until=now, anchor="ingest")
    with repo._connect() as conn:  # noqa: SLF001
        event_ids = {
            str(r["article_id"])
            for r in conn.execute(
                f"SELECT article_id FROM articles WHERE {event_pop.where}",  # noqa: S608
                event_pop.params,
            ).fetchall()
        }
        ingest_ids = {
            str(r["article_id"])
            for r in conn.execute(
                f"SELECT article_id FROM articles WHERE {ingest_pop.where}",  # noqa: S608
                ingest_pop.params,
            ).fetchall()
        }

    assert event_ids == {"art-recent"}
    assert ingest_ids == {"art-backfilled", "art-recent"}


def test_one_row_per_article_keeps_article_whose_min_id_row_is_duplicate(tmp_path: Path) -> None:
    """最小 id の行が duplicate_of 付きでも、内側の除外により正規行が生き残る。"""
    repo = RunHistoryRepository(db_path=tmp_path / "pop_dup.db")
    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    run_1 = repo.start_run(RunRecord(pipeline="rss", started_at=now, dry_run=False))
    run_2 = repo.start_run(RunRecord(pipeline="rss", started_at=now, dry_run=False))

    # 最小 id: duplicate_of あり
    _insert_article(
        repo,
        run_id=run_1,
        article_id="art-dup-first",
        created_at=now - timedelta(hours=2),
        published_at=now - timedelta(hours=2),
        duplicate_of="art-orig",
    )
    # 次の id: 重複でない正規行
    _insert_article(
        repo,
        run_id=run_2,
        article_id="art-dup-first",
        created_at=now - timedelta(hours=1),
        published_at=now - timedelta(hours=1),
        duplicate_of=None,
    )
    # 分析専用のみの行 (除外されるべき)
    _insert_article(
        repo,
        run_id=run_2,
        article_id="art-analysis-only",
        created_at=now - timedelta(hours=1),
        published_at=now - timedelta(hours=1),
        analysis_only="low_importance",
    )

    pop = population(alias="a.", since=now - timedelta(days=1), until=now)
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            f"SELECT a.article_id FROM articles a WHERE {pop.where}",  # noqa: S608
            pop.params,
        ).fetchall()

    assert [str(r["article_id"]) for r in rows] == ["art-dup-first"]


@pytest.mark.parametrize("bad_alias", ["a", "a1.", "a; DROP TABLE articles;--", "A."])
def test_population_rejects_invalid_alias(bad_alias: str) -> None:
    with pytest.raises(ValueError, match="alias"):
        population(alias=bad_alias)


@pytest.mark.parametrize("bad_status", ["posted; --", "POSTED", ""])
def test_population_rejects_invalid_status(bad_status: str) -> None:
    with pytest.raises(ValueError, match="status"):
        population(status=bad_status)


def test_representative_row_ranks_high_above_medium(tmp_path: Path) -> None:
    """代表行は posted 優先、次に high > medium > low、次に大きい id を選ぶ (DA-22)。"""
    repo = RunHistoryRepository(db_path=tmp_path / "rep.db")
    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    run_1 = repo.start_run(RunRecord(pipeline="rss", started_at=now, dry_run=False))
    run_2 = repo.start_run(RunRecord(pipeline="rss", started_at=now, dry_run=False))
    run_3 = repo.start_run(RunRecord(pipeline="rss", started_at=now, dry_run=False))

    # 文字列順では 'medium' > 'high' だが、代表行は 'high' を選ぶべき
    _insert_article(
        repo,
        run_id=run_1,
        article_id="art-rank",
        created_at=now,
        status="posted",
        importance="high",
    )
    _insert_article(
        repo,
        run_id=run_2,
        article_id="art-rank",
        created_at=now,
        status="posted",
        importance="medium",
    )
    # skipped_duplicate が high でも posted の low が優先される
    _insert_article(
        repo,
        run_id=run_1,
        article_id="art-status",
        created_at=now,
        status="skipped_duplicate",
        importance="high",
    )
    _insert_article(
        repo,
        run_id=run_3,
        article_id="art-status",
        created_at=now,
        status="posted",
        importance="low",
    )

    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            f"SELECT a.article_id, a.status, a.importance FROM {representative_row_sql()} rep "  # noqa: S608
            "JOIN articles a ON a.id = rep.id ORDER BY a.article_id"
        ).fetchall()

    got = {str(r["article_id"]): (str(r["status"]), str(r["importance"])) for r in rows}
    assert got == {
        "art-rank": ("posted", "high"),
        "art-status": ("posted", "low"),
    }
