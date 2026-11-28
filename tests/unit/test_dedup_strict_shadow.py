"""``src/pipeline/dedup_strict_shadow.py`` (影の記録) のテスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from src.cti.dedup_strict import DedupStrictOptions
from src.cti.identity_dedup import check_pre_post_dedup
from src.pipeline.dedup_strict_shadow import record_dedup_strict_shadow
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.tools.discord_publisher import BriefingMessage

STRICT = DedupStrictOptions(root_delivered=True, victim_primary=True)


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    r = RunHistoryRepository(db_path=tmp_path / "s.db")
    run_id = r.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="x", dry_run=False))
    r.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="suppressed",
            title="t",
            url="https://example.com/s",
            status="posted",
            category="breach",
            posted_channel=None,
            created_at=datetime.now(UTC) - timedelta(hours=1),
        )
    )
    r.add_article_entities("suppressed", [("victim_org", "被害組織X")])
    return r


def _msg() -> BriefingMessage:
    return BriefingMessage(
        title="t",
        importance="medium",
        category="breach",
        summary="s",
        metadata={"victim_orgs": ["被害組織X"]},
    )


def _run(repo: RunHistoryRepository, options: DedupStrictOptions | None) -> list[Any]:
    seen_keys: dict[str, str] = {"k": "a0"}
    production = check_pre_post_dedup(
        msg=_msg(),
        art_id="new",
        channel="watch",
        dedup_repo=repo,
        article=None,
        cross_channel_seen_keys={},
        cross_channel_seen_cves={},
    )
    with capture_logs() as logs:
        record_dedup_strict_shadow(
            options=options,
            production=production,
            msg=_msg(),
            art_id="new",
            channel="watch",
            dedup_repo=repo,
            article=None,
            seen_keys=seen_keys,
            seen_cves={},
            suppressed_in_run={"a0"},
        )
    assert seen_keys == {"k": "a0"}  # 本番の写像は汚さない
    return [e for e in logs if e["event"] == "dedup_strict_shadow"]


def test_logs_would_release_when_root_was_never_delivered(repo: RunHistoryRepository) -> None:
    events = _run(repo, STRICT)

    assert len(events) == 1
    assert events[0]["would_release"] is True
    assert events[0]["old_layer"] == "victim_org dedup"
    assert events[0]["new_layer"] == ""


def test_no_options_does_nothing(repo: RunHistoryRepository) -> None:
    assert _run(repo, None) == []
