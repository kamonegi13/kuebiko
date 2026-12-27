"""scripts/backfill_event_source_ids.py (CT-16) のテスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from scripts.backfill_event_source_ids import run_backfill
from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository


def _seed_article(
    repo: RunHistoryRepository, run_id: int, aid: str, title: str, feed: str
) -> None:
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=aid,
            url=f"https://kuebiko.example/{aid}",
            title=title,
            feed_title=feed,
            status="posted",
        )
    )


def _seed_event(
    repo: RunHistoryRepository,
    item_id: str,
    member_ids: list[str],
    *,
    prompt_text: str = "",
    source_ids: list[str] | None = None,
) -> None:
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    repo.create_event_item(
        item_id=item_id,
        origin="live",
        first_reported_at=now,
        last_reported_at=now,
        importance="high",
        independent_sources=len(member_ids),
    )
    for idx, aid in enumerate(member_ids):
        repo.add_event_member(
            item_id=item_id,
            article_id=aid,
            joined_at=datetime(2026, 12, 27, 10, idx, tzinfo=UTC),
            contributed_new_facts=True,
            join_signal="seed",
        )
    repo.record_event_version(
        item_id=item_id,
        version=1,
        generated_at=now,
        model="m",
        prompt_version="eventnews-v8",
        headline="h",
        body_json=json.dumps({"bluf": "b", "facts": [{"text": "f", "source_index": 1}]}),
        new_facts_json="[]",
        verified_at=now,
        dropped_lines=0,
        repaired_ids=0,
        prompt_text=prompt_text,
        source_ids=source_ids,
    )
    repo.update_event_item(item_id, {"current_version": 1, "updated_at": now})


def test_dry_run_and_apply_resolve_gi_prompt_and_skip_ambiguous(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "test.db")
    run_id = repo.start_run(
        RunRecord(
            pipeline="test",
            trigger="manual",
            dry_run=False,
            status="running",
            started_at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC).isoformat(),
        )
    )
    _seed_article(repo, run_id, "a1", "News Title", "NewsFeed")
    _seed_article(repo, run_id, "a2", "Official Title", "CISA")
    _seed_article(repo, run_id, "a3", "Same Title", "FeedX")
    _seed_article(repo, run_id, "a4", "Same Title", "FeedX")

    # 1. generation_inputs から解決 (参加順 a1,a2 に対し生成順 a2,a1)
    _seed_event(repo, "ev-gi", ["a1", "a2"])
    repo.record_generation_input(
        step="eventnews",
        model="m",
        product_kind="eventnews",
        product_id="ev-gi:v1",
        prompt_sha256="deadbeef",
        prompt_text="p",
        input_json=json.dumps(
            {
                "members": [
                    {"n": 1, "article_id": "a2"},
                    {"n": 2, "article_id": "a1"},
                ]
            }
        ),
    )

    # 2. prompt_text から一意照合で解決
    prompt_ok = (
        "[1] **Official Title** (CISA, 2026-12-27T10:00:00+00:00)\n  body\n\n"
        "[2] **News Title** (NewsFeed, 2026-12-27T10:00:00+00:00)\n  body\n\n"
        "## 識別子カタログ\n(なし)\n"
    )
    _seed_event(repo, "ev-prompt", ["a1", "a2"], prompt_text=prompt_ok)

    # 3. 題と媒体が重複し一意に決まらない → スキップ
    prompt_amb = (
        "[1] **Same Title** (FeedX, 2026-12-27T10:00:00+00:00)\n  body\n\n"
        "## 識別子カタログ\n(なし)\n"
    )
    _seed_event(repo, "ev-amb", ["a3", "a4"], prompt_text=prompt_amb)

    # 4. すでに source_ids がある版 → 触らない
    _seed_event(repo, "ev-already", ["a1"], source_ids=["a1"])

    # 5. 別の [N] が同一 article_id に写像される版 → 重複なのでスキップ (V21 照合条件)
    prompt_dup = (
        "[1] **Official Title** (CISA, 2026-12-27T10:00:00+00:00)\n  body\n\n"
        "[2] **Official Title** (CISA, 2026-12-27T10:00:00+00:00)\n  body\n\n"
        "## 識別子カタログ\n(なし)\n"
    )
    _seed_event(repo, "ev-dup", ["a1", "a2"], prompt_text=prompt_dup)

    dump = tmp_path / "dry.jsonl"
    dry = run_backfill(repo, apply=False, out_jsonl=dump)
    assert dry["dry_run"] is True
    assert dry["scanned"] == 4
    assert dry["filled_gi"] == 1
    assert dry["filled_prompt"] == 1
    assert dry["skipped_total"] == 2
    assert dry["skipped_by_reason"] == {"ambiguous_title": 1, "duplicate_article_id": 1}
    assert dry["applied"] == 0
    assert repo.list_event_versions("ev-gi")[0].source_ids == ()
    assert len(dump.read_text(encoding="utf-8").splitlines()) == 4

    applied = run_backfill(repo, apply=True, batch_size=1)
    assert applied["dry_run"] is False
    assert applied["applied"] == 2
    assert repo.list_event_versions("ev-gi")[0].source_ids == ("a2", "a1")
    assert repo.list_event_versions("ev-prompt")[0].source_ids == ("a2", "a1")
    assert repo.list_event_versions("ev-amb")[0].source_ids == ()
    assert repo.list_event_versions("ev-dup")[0].source_ids == ()
    assert repo.list_event_versions("ev-already")[0].source_ids == ("a1",)
