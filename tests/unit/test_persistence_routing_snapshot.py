"""AN-06: 配信時点の深刻さ・関連性 4 値が articles に保存・読み出しされるテスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.pipeline.persistence import _persist_article_outcomes
from src.storage.records import RunRecord
from src.storage.run_history import RunHistoryRepository
from src.tools.article_model import Article
from src.tools.discord_publisher import BriefingMessage, Source


def test_snapshot_saved_with_article(tmp_path: Path) -> None:
    db = tmp_path / "routing_snap.db"
    repo = RunHistoryRepository(db_path=db)
    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    run_id = repo.start_run(RunRecord(started_at=now, pipeline="rss", dry_run=False))

    article = Article(
        id="art-snap-1",
        title="Critical vulnerability",
        url="https://kuebiko.example/snap1",
        summary_html="",
        feed_title="Feed",
        feed_url="https://kuebiko.example/rss",
        published=now,
    )
    msg = BriefingMessage(
        title="重大脆弱性の悪用",
        bluf="",
        importance="high",
        category="apt",
        summary="要約本文",
        sources=[Source(title="Feed", url=article.url, language="auto")],
        metadata={
            "routing_rule_id": "v2_alert_s3",
            "routing_reason": "S3 かつ日本関連",
            "routing_snapshot": {
                "severity": "S3",
                "severity_basis": "kev",
                "jp": "targeted",
                "relevant": True,
            },
        },
    )
    outcomes: list[dict[str, object]] = [
        {
            "article_id": article.id,
            "status": "posted",
            "posted_channel": "alert",
            "importance": "high",
            "category": "apt",
            "summary": "要約本文",
            "msg": msg,
        }
    ]
    _persist_article_outcomes(
        outcomes=outcomes,
        articles_by_id={article.id: article},
        dedup_repo=repo,
        run_id=run_id,
    )
    saved = repo.get_article("art-snap-1")
    assert saved is not None
    assert saved.routing_rule_id == "v2_alert_s3"
    assert saved.routing_severity == "S3"
    assert saved.routing_severity_basis == "kev"
    assert saved.routing_jp == "targeted"
    assert saved.routing_relevant == 1
