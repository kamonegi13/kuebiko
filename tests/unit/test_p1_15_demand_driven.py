"""Phase 1-15a/b/c: 需要駆動翻訳・hourly-upkeep 順序変更・Spotlight 差分スキップ単体テスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.scheduler import job_registry as jr
from src.spotlight.runner import _has_new_pir_activity
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.ui.services.body_translate_backlog import _filter_lane_eager_ids


def test_hourly_upkeep_places_body_translate_backlog_at_tail() -> None:
    by_id = {j.id: j for j in jr.default_jobs()}
    steps = by_id["hourly-upkeep"].steps
    assert steps[0] == "kev-refresh-hourly"
    assert steps[-1] == "body-translate-backlog"
    assert steps.index("severity-axes-hourly") < steps.index("body-translate-backlog")


def test_body_translate_lane_filter_selects_eager_and_pushed_only(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "bt.db")
    now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
    run_id = repo.start_run(
        RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
    )
    for aid, imp, ch, eager in (
        ("a-low-skip", "low", "watch", False),
        ("a-eager", "medium", "watch", True),
        ("a-pushed", "medium", "alert", None),
        ("a-high", "high", None, None),
    ):
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id=aid,
                title=aid,
                url=f"https://example.com/{aid}",
                feed_title="Feed",
                importance=imp,
                category="news",
                status="posted",
                posted_channel=ch,
                created_at=now,
            )
        )
        if eager is not None:
            with repo._connect() as conn:  # noqa: SLF001
                conn.execute(
                    "UPDATE articles SET lanes_json = ? WHERE article_id = ?",
                    (json.dumps({"lanes": ["A1"], "eager_translate": eager}), aid),
                )

    picked = _filter_lane_eager_ids(repo, ["a-low-skip", "a-eager", "a-pushed", "a-high"], limit=10)
    assert picked == ["a-eager", "a-pushed", "a-high"]


def test_spotlight_has_new_pir_activity_detects_delta(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "sp.db")
    last_gen = datetime(2026, 12, 30, 0, 0, tzinfo=UTC)
    run_id = repo.start_run(
        RunRecord(started_at=last_gen, pipeline="test", dry_run=False, triggered_by="manual")
    )
    # 過去記事のみ -> 新規活動なし
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-old",
            title="Old",
            url="https://example.com/old",
            feed_title="F",
            importance="high",
            category="apt",
            status="posted",
            created_at=last_gen - timedelta(hours=2),
        )
    )
    repo.add_article_entities("art-old", [("pir", "pir_china_apt")])
    assert _has_new_pir_activity(repo, "pir_china_apt", last_gen) is False

    # last_gen より新しい一致記事が入れば True
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id="art-new",
            title="New",
            url="https://example.com/new",
            feed_title="F",
            importance="high",
            category="apt",
            status="posted",
            created_at=last_gen + timedelta(hours=1),
        )
    )
    repo.add_article_entities("art-new", [("pir", "pir_china_apt")])
    assert _has_new_pir_activity(repo, "pir_china_apt", last_gen) is True


def test_body_translate_lane_only_flag_defaults_on_and_supports_rollback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.ui.services.body_translate_backlog import _lane_only_enabled

    monkeypatch.delenv("BODY_TRANSLATE_LANE_ONLY", raising=False)
    assert _lane_only_enabled() is True
    monkeypatch.setenv("BODY_TRANSLATE_LANE_ONLY", "0")
    assert _lane_only_enabled() is False
