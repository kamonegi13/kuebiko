"""薄い本文から要約を作られた extract_failed の行への除外の印 (2026-11-28)。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts.archive.mark_thin_reprocessed_rows import (
    EXCLUDED_REASON,
    apply_mark,
    select_targets,
)
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord

_IN = datetime(2026, 11, 10, 3, 0, tzinfo=UTC)
_OUT = datetime(2026, 10, 1, 3, 0, tzinfo=UTC)


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "thin.db")


def _add(
    repo: RunHistoryRepository,
    rid: int,
    aid: str,
    *,
    status: str = "extract_failed",
    reason: str | None = "degenerate_body: thin_body",
    summary: str | None = "要約",
    body: str = "短い",
    created: datetime = _IN,
) -> None:
    repo.add_article(
        ArticleRecord(
            run_id=rid,
            article_id=aid,
            title=aid,
            url=f"https://example.com/{aid}",
            status=status,  # type: ignore[arg-type]
            failure_reason=reason,
            summary=summary,
            created_at=created,
        )
    )
    # add_article は body を書かない (本文は取得後の別更新) ので直接入れる
    with repo._connect() as conn:
        conn.execute("UPDATE articles SET body = ? WHERE article_id = ?", (body, aid))


def _seed(repo: RunHistoryRepository) -> None:
    rid = repo.start_run(RunRecord(started_at=_IN, pipeline="x", dry_run=False))
    _add(repo, rid, "hit")
    _add(repo, rid, "hit-probe", reason="degenerate_body: thin_body_probe")
    _add(repo, rid, "no-summary", summary=None)
    _add(repo, rid, "long-body", body="x" * 600)
    _add(repo, rid, "posted", status="posted", reason=None)
    _add(repo, rid, "other-reason", reason="timeout")
    _add(repo, rid, "old", created=_OUT)


def test_select_targets_picks_only_thin_summarized_failed_rows(repo: RunHistoryRepository) -> None:
    _seed(repo)
    with repo._connect() as conn:
        got = select_targets(conn, "2026-11-05", "2026-11-20")
    assert sorted(t["article_id"] for t in got) == ["hit", "hit-probe"]


def test_apply_marks_rows_and_backs_up_originals(repo: RunHistoryRepository) -> None:
    _seed(repo)
    with repo._connect() as conn:
        ids = [int(t["id"]) for t in select_targets(conn, "2026-11-05", "2026-11-20")]
    backup, updated = apply_mark(repo, ids, "t1")
    assert updated == 2
    with repo._connect() as conn:
        marked = conn.execute(
            "SELECT article_id, failure_reason, summary, body FROM articles"
            " WHERE failure_reason = ?",
            (EXCLUDED_REASON,),
        ).fetchall()
        saved = conn.execute(f"SELECT article_id, failure_reason FROM {backup}").fetchall()  # noqa: S608
        again = select_targets(conn, "2026-11-05", "2026-11-20")
    assert {r["article_id"] for r in marked} == {"hit", "hit-probe"}
    assert all(r["summary"] == "要約" and r["body"] == "短い" for r in marked)  # 消さない
    assert {r["article_id"]: r["failure_reason"] for r in saved} == {
        "hit": "degenerate_body: thin_body",
        "hit-probe": "degenerate_body: thin_body_probe",
    }
    assert again == []  # 再実行しても二重に印を付けない


def test_rollback_sql_restores_original_reason(repo: RunHistoryRepository) -> None:
    _seed(repo)
    with repo._connect() as conn:
        ids = [int(t["id"]) for t in select_targets(conn, "2026-11-05", "2026-11-20")]
    backup, _ = apply_mark(repo, ids, "t2")
    with repo.atomic(), repo._connect() as conn:
        conn.execute(
            "UPDATE articles SET failure_reason = ("  # noqa: S608
            f"SELECT b.failure_reason FROM {backup} b WHERE b.id = articles.id)"
            " WHERE failure_reason LIKE 'excluded: thin_reprocess%'"
        )
        rows = conn.execute(
            "SELECT failure_reason FROM articles WHERE article_id = 'hit'"
        ).fetchall()
    assert rows[0]["failure_reason"] == "degenerate_body: thin_body"
