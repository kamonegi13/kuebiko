"""CT-15: scripts/retro_body_ja_loop.py の dry-run と apply の契約テスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from scripts import retro_body_ja_loop as mod
from src.storage.records import RunRecord
from src.storage.run_history import RunHistoryRepository


def _seed(tmp_path: Path) -> RunHistoryRepository:
    repo = RunHistoryRepository(db_path=tmp_path / "loop.db")
    run_id = repo.start_run(
        RunRecord(
            started_at=datetime(2026, 12, 27, tzinfo=UTC),
            pipeline="direct-rss-fetch",
            dry_run=False,
        )
    )
    now = "2026-12-27T00:00:00+00:00"
    with repo._connect() as con:
        looped_ja = "正常な文" + "退役" * 25
        con.execute(
            "INSERT INTO articles "
            "(run_id, article_id, url, title, status, body, body_ja, created_at) "
            "VALUES (?, ?, ?, ?, 'posted', ?, ?, ?)",
            (run_id, "a-loop", "https://kuebiko.example/1", "t1", "Normal body.", looped_ja, now),
        )
        con.execute(
            "INSERT INTO articles "
            "(run_id, article_id, url, title, status, body, body_ja, created_at) "
            "VALUES (?, ?, ?, ?, 'posted', ?, ?, ?)",
            (
                run_id,
                "a-ok",
                "https://kuebiko.example/2",
                "t2",
                "Normal body.",
                "普通の翻訳文です。",
                now,
            ),
        )
        con.execute(
            "INSERT INTO articles "
            "(run_id, article_id, url, title, status, body, body_ja, created_at) "
            "VALUES (?, ?, ?, ?, 'posted', ?, ?, ?)",
            (run_id, "a-src-loop", "https://kuebiko.example/3", "t3", "=-" * 25, "=-" * 25, now),
        )
    repo.save_body_ja_chunk("a-loop", 0, 1, "h1", "退役" * 25)
    return repo


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    repo = _seed(tmp_path)

    found = mod.run(repo, apply=False)

    assert [r.article_id for r in found] == ["a-loop"]
    with repo._connect() as con:
        row = con.execute("SELECT body_ja FROM articles WHERE article_id = 'a-loop'").fetchone()
        assert row is not None and "退役" in row["body_ja"]
        tables = {
            r["name"]
            for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert mod.BACKUP_TABLE not in tables
    assert repo.get_body_ja_chunks("a-loop", "h1") != {}


def test_apply_backs_up_and_clears_looped_translation(tmp_path: Path) -> None:
    repo = _seed(tmp_path)

    found = mod.run(repo, apply=True)

    assert [r.article_id for r in found] == ["a-loop"]
    with repo._connect() as con:
        row = con.execute("SELECT body_ja FROM articles WHERE article_id = 'a-loop'").fetchone()
        assert row is not None and row["body_ja"] is None
        ok_row = con.execute("SELECT body_ja FROM articles WHERE article_id = 'a-ok'").fetchone()
        assert ok_row is not None and ok_row["body_ja"] == "普通の翻訳文です。"
        bak = con.execute(f"SELECT id, body_ja FROM {mod.BACKUP_TABLE}").fetchall()
        assert len(bak) == 1 and "退役" in bak[0]["body_ja"]
    assert repo.get_body_ja_chunks("a-loop", "h1") == {}
