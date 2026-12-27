"""総括 pool の事象あたり上限 (SYNTHESIS_POOL_PER_EVENT) の単体テスト (AN-09b)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository
from src.synthesis import generator as syn_gen
from src.synthesis.generator import _build_high_importance_cross_axis


def test_pool_caps_articles_per_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SYNTHESIS_POOL_PER_EVENT=2 で 1 事象 5 記事が 2 記事に絞られ、別事象が拾われる (AN-09b)。"""
    repo = RunHistoryRepository(db_path=tmp_path / "pool.db")
    now = datetime.now(UTC)
    run_id = repo.start_run(RunRecord(started_at=now, pipeline="rss", dry_run=False))

    # 事象 ev-big に属する 5 記事 (うち先頭 2 件は同一媒体 Feed0)
    for i in range(5):
        t = now - timedelta(minutes=i)
        feed = "Feed0" if i < 2 else f"Feed{i}"
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id=f"big-{i}",
                title=f"Big Event #{i}",
                url=f"https://example.test/big-{i}",
                feed_title=feed,
                feed_url=f"https://example.test/{feed}",
                status="posted",
                importance="high",
                category="incident",
                created_at=t,
                published_at=t,
            )
        )
    # 別事象 ev-other の記事 1 件 (時刻は古いので limit=3 だと cap 無しでは落ちる)
    t_other = now - timedelta(minutes=30)
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="other-1",
            title="Other Event",
            url="https://example.test/other-1",
            feed_title="FeedOther",
            feed_url="https://example.test/other",
            status="posted",
            importance="high",
            category="incident",
            created_at=t_other,
            published_at=t_other,
        )
    )

    with repo._connect() as conn:  # noqa: SLF001
        iso = now.isoformat()
        for iid in ("ev-big", "ev-other"):
            conn.execute(
                "INSERT INTO event_items (id, importance, status, origin,"
                " first_reported_at, last_reported_at, created_at, updated_at)"
                " VALUES (?, 'high', 'active', 'live', ?, ?, ?, ?)",
                (iid, iso, iso, iso, iso),
            )
        for i in range(5):
            conn.execute(
                "INSERT INTO event_item_members (item_id, article_id, joined_at, join_signal)"
                " VALUES ('ev-big', ?, ?, 'seed')",
                (f"big-{i}", iso),
            )
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at, join_signal)"
            " VALUES ('ev-other', 'other-1', ?, 'seed')",
            (iso,),
        )

    # 旗 0 (既定): limit=3 で big-0..2 のみ
    monkeypatch.setenv("SYNTHESIS_POOL_PER_EVENT", "0")
    uncapped = _build_high_importance_cross_axis(lookback_hours=24, db_path=repo.db_path, limit=3)
    assert [r["article_id"] for r in uncapped] == ["big-0", "big-1", "big-2"]

    # 旗 2: ev-big から異なる媒体 2 件 (big-0=Feed0, big-2=Feed2) + ev-other (other-1)
    monkeypatch.setenv("SYNTHESIS_POOL_PER_EVENT", "2")
    logged: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(syn_gen._log, "info", lambda ev, **kw: logged.append((ev, kw)))  # noqa: SLF001
    capped = _build_high_importance_cross_axis(lookback_hours=24, db_path=repo.db_path, limit=3)
    assert [r["article_id"] for r in capped] == ["big-0", "big-2", "other-1"]
    hits = [kw for ev, kw in logged if ev == "synthesis_pool_capped"]
    assert len(hits) == 1
    assert hits[0]["input"] == 6
    assert hits[0]["kept"] == 3
