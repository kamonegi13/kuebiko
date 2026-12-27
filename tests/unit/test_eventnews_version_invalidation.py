"""構成記事を抜いた事象の旧版無効化 (DA-11) のテスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from src.eventnews.models import ItemState
from src.eventnews.runner import _LiveItem, _next_event_version
from src.storage.run_history import RunHistoryRepository


def _create_event_with_version(
    repo: RunHistoryRepository,
    item_id: str,
    members: list[tuple[str, str]],
    *,
    version: int = 1,
) -> None:
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    repo.create_event_item(
        item_id=item_id,
        origin="live",
        first_reported_at=now,
        last_reported_at=now,
        importance="high",
        independent_sources=len(members),
    )
    for idx, (aid, sig) in enumerate(members):
        repo.add_event_member(
            item_id=item_id,
            article_id=aid,
            joined_at=datetime(2026, 12, 27, 10, idx, tzinfo=UTC),
            contributed_new_facts=True,
            join_signal=sig,
        )
    repo.record_event_version(
        item_id=item_id,
        version=version,
        generated_at=now,
        model="m",
        prompt_version="eventnews-v9-slim",
        headline=f"Headline v{version}",
        body_json=json.dumps({"bluf": "b", "facts": [{"text": "f", "source_index": 2}]}),
        new_facts_json="[]",
        verified_at=now,
        dropped_lines=0,
        repaired_ids=0,
    )
    repo.update_event_item(item_id, {"current_version": version, "updated_at": now})


def test_move_member_hides_old_versions(tmp_path: Path) -> None:
    """move_event_member / delete_event_members が元の事象の旧い版を無効化して隠す。"""
    repo = RunHistoryRepository(db_path=tmp_path / "test.db")
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    _create_event_with_version(repo, "ev-from", [("a1", "seed"), ("a2", "cve")])
    repo.create_event_item(
        item_id="ev-to",
        origin="live",
        first_reported_at=now,
        last_reported_at=now,
        importance="high",
        independent_sources=1,
    )

    assert len(repo.list_event_versions("ev-from")) == 1
    assert "ev-from" in repo.latest_event_versions(["ev-from"])

    moved = repo.move_event_member(
        article_id="a2", from_item="ev-from", to_item="ev-to", join_signal="split"
    )
    assert moved == 1
    assert repo.list_event_versions("ev-from") == []
    assert repo.latest_event_versions(["ev-from"]) == {}

    # delete_event_members も同様に旧版を無効化する
    _create_event_with_version(repo, "ev-del", [("b1", "seed"), ("b2", "merge_absorbed")])
    removed = repo.delete_event_members("ev-del", ["b2"], only_join_signal="merge_absorbed")
    assert removed == 1
    assert repo.list_event_versions("ev-del") == []
    assert repo.latest_event_versions(["ev-del"]) == {}


def test_merge_keeps_old_body_visible(tmp_path: Path) -> None:
    """合流による current_version=0 は版を無効化しないため、旧い本文が引き続き見える。"""
    repo = RunHistoryRepository(db_path=tmp_path / "test.db")
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    _create_event_with_version(repo, "ev-merge", [("a1", "seed"), ("a2", "cve")])
    repo.update_event_item("ev-merge", {"current_version": 0, "updated_at": now})

    versions = repo.list_event_versions("ev-merge")
    assert len(versions) == 1
    assert versions[0].version == 1
    latest = repo.latest_event_versions(["ev-merge"])
    assert "ev-merge" in latest
    assert latest["ev-merge"].version == 1


def test_next_version_counts_invalidated(tmp_path: Path) -> None:
    """無効化された版も max_event_version に数えられ、次の版番号が衝突しない。"""
    repo = RunHistoryRepository(db_path=tmp_path / "test.db")
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    _create_event_with_version(repo, "ev-ver", [("a1", "seed"), ("a2", "cve")], version=2)
    repo.create_event_item(
        item_id="ev-dst",
        origin="live",
        first_reported_at=now,
        last_reported_at=now,
        importance="high",
        independent_sources=1,
    )
    repo.move_event_member(
        article_id="a2", from_item="ev-ver", to_item="ev-dst", join_signal="split"
    )
    repo.update_event_item("ev-ver", {"current_version": 0, "updated_at": now})

    assert repo.list_event_versions("ev-ver") == []
    assert repo.max_event_version("ev-ver") == 2

    state = ItemState(
        item_id="ev-ver",
        first_reported_at=now,
        last_reported_at=now,
        status="new",
        importance="high",
        current_version=0,
        member_ids=("a1",),
    )
    assert _next_event_version(repo, _LiveItem(snapshot=state, members=[])) == 3
