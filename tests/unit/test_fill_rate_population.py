"""fill-rate 監査の母集団 (分母) の定義の固定 (V1-FILLRATE-POP、v1 §4 #12)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest

from src.storage.db_backend import connect
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.ui.services.fill_rate_audit import METRICS, fetch_daily_rows

_SINCE = (datetime.now(UTC) - timedelta(days=7)).date().isoformat()


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "pop.db")


def _add(
    repo: RunHistoryRepository,
    article_id: str,
    *,
    feed_title: str = "f",
    status: Literal["posted", "collected"] = "posted",
    body_source: str | None = None,
    victim_country_iso: str | None = None,
) -> None:
    run_id = repo.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="x", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            title=f"t-{article_id}",
            url=f"https://example.com/{article_id}",
            feed_title=feed_title,
            summary="s",
            importance="medium",
            posted_channel="watch" if status == "posted" else None,
            status=status,
            category="apt",
            body_source=body_source,
            victim_country_iso=victim_country_iso,
            created_at=datetime.now(UTC) - timedelta(days=1),
        ),
    )
    if body_source:
        repo.update_article_body(article_id, "本文", source=body_source)


def _rows(repo: RunHistoryRepository, key: str) -> tuple[int, int]:
    metric = next(m for m in METRICS if m.key == key)
    con = connect(repo.db_path)
    try:
        rows = fetch_daily_rows(con, metric, _SINCE)
    finally:
        con.close()
    return (sum(r[1] for r in rows), sum(r[2] for r in rows))


def test_full_body_excludes_grok_and_ransomware_from_denominator(
    repo: RunHistoryRepository,
) -> None:
    _add(repo, "a1", body_source="full_extract")
    _add(repo, "a2", body_source="feed_summary")
    _add(repo, "grok:1", feed_title="Grok", body_source="grok")
    _add(repo, "g2", feed_title="grok", body_source="grok")
    _add(repo, "r1", feed_title="ransomware.live", body_source=None)

    n, filled = _rows(repo, "full_body")

    assert (n, filled) == (2, 1)


def test_daily_brief_discord_text_is_not_an_article_metric() -> None:
    assert "daily_brief_discord_text" not in {m.key for m in METRICS}


def test_ransomware_collected_population_is_collected_ransomware_only(
    repo: RunHistoryRepository,
) -> None:
    _add(repo, "c1", feed_title="ransomware.live", status="collected", victim_country_iso="US")
    _add(repo, "c2", feed_title="ransomware.live", status="collected")
    _add(repo, "p1", feed_title="ransomware.live", status="posted", victim_country_iso="JP")
    _add(repo, "o1", feed_title="other", status="collected", victim_country_iso="US")

    n, filled = _rows(repo, "ransomware_collected_country")

    assert (n, filled) == (2, 1)


def test_other_metrics_still_count_posted_only(repo: RunHistoryRepository) -> None:
    _add(repo, "a1")
    _add(repo, "c1", feed_title="ransomware.live", status="collected")

    n, _ = _rows(repo, "technical_axis")

    assert n == 1
