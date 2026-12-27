"""事象の根ヘルパ (src/storage/event_roots.py) の単体テスト (M9/M10)。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.storage.event_roots import article_roots, item_roots
from src.storage.run_history import RunHistoryRepository


def _seed_item(repo: RunHistoryRepository, item_id: str, merged_into: str | None = None) -> None:
    now = datetime.now(UTC).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_items (id, importance, status, origin,"
            " first_reported_at, last_reported_at, created_at, updated_at, merged_into)"
            " VALUES (?, 'medium', 'active', 'live', ?, ?, ?, ?, ?)",
            (item_id, now, now, now, now, merged_into),
        )


def test_item_roots_follows_three_hops(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "roots.db")
    _seed_item(repo, "root", None)
    _seed_item(repo, "mid2", "root")
    _seed_item(repo, "mid1", "mid2")
    _seed_item(repo, "leaf", "mid1")

    with repo._connect() as conn:  # noqa: SLF001
        got = item_roots(conn, ["leaf", "mid1", "root", "unknown"])

    assert got == {"leaf": "root", "mid1": "root", "root": "root", "unknown": "unknown"}


def test_cycle_is_bounded(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "cycle.db")
    _seed_item(repo, "a", "b")
    _seed_item(repo, "b", "a")

    with repo._connect() as conn:  # noqa: SLF001
        got = item_roots(conn, ["a", "b"])

    assert set(got.keys()) == {"a", "b"}
    assert got["a"] in {"a", "b"}
    assert got["b"] in {"a", "b"}


def test_article_roots_resolves_through_chain(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "art_roots.db")
    _seed_item(repo, "root", None)
    _seed_item(repo, "absorbed", "root")
    now = datetime.now(UTC).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at, join_signal)"
            " VALUES ('absorbed', 'art-1', ?, 'seed')",
            (now,),
        )
        got = article_roots(conn, ["art-1", "art-missing"])

    assert got == {"art-1": "root"}
