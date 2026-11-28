"""同じ article_id が 1 run で 2 行になり、自分自身を重複元にする不具合 (2026-11-28 監査 P0-2)。

原因: 同じレポートが同じ投稿 (tweet_id / post_key) を 2 回含むと per-tweet の sub_id が衝突し、
2 件目が「1 件目の配信」を根として duplicate_of=自分 の行になっていた。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.cti.identity_dedup import DedupGateResult
from src.pipeline.grok_convert import unique_by_subarticle_id
from src.pipeline.orchestrator import _record_duplicate_outcome
from src.pipeline.persistence import _persist_article_outcomes
from src.storage.run_history import RunHistoryRepository, RunRecord
from src.tools.article_model import Article
from src.tools.discord_publisher import BriefingMessage

NOW = datetime(2026, 11, 28, 3, 0, tzinfo=UTC)


def _msg(tweet_id: str) -> BriefingMessage:
    return BriefingMessage(
        title="t", importance="medium", category="other", summary="s",
        metadata={"tweet_id": tweet_id},
    )  # fmt: skip


def test_unique_by_subarticle_id_drops_repeated_post_in_one_report() -> None:
    a, b, c = _msg("1"), _msg("1"), _msg("2")

    kept, dropped = unique_by_subarticle_id("grok:r1", [a, b, c])

    assert dropped == 1
    assert [sid for sid, _ in kept] == ["grok:r1#1", "grok:r1#2"]
    assert kept[0][1] is a


def test_record_duplicate_outcome_never_points_at_itself() -> None:
    outcome: dict[str, object] = {"article_id": "grok:r1#1"}
    gate = DedupGateResult(failure_reason="same key", prior_article_id="grok:r1#1")

    _record_duplicate_outcome(outcome, _msg("1"), gate, keep=True)

    assert "duplicate_of" not in outcome


def test_record_duplicate_outcome_keeps_other_root() -> None:
    outcome: dict[str, object] = {"article_id": "grok:r1#2"}
    gate = DedupGateResult(failure_reason="same key", prior_article_id="grok:r1#1")

    _record_duplicate_outcome(outcome, _msg("2"), gate, keep=True)

    assert outcome["duplicate_of"] == "grok:r1#1"


def test_persist_writes_one_row_per_article_id(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "t.db")
    run_id = repo.start_run(RunRecord(started_at=NOW, pipeline="x", dry_run=False))
    art = Article(
        id="grok:r1#1", title="t", url="https://x.com/a/status/1", summary_html="",
        published=NOW, feed_title="f", feed_url="https://example.com/",
    )  # fmt: skip
    delivered: dict[str, object] = {
        "article_id": "grok:r1#1", "status": "posted", "posted_channel": "watch",
    }  # fmt: skip
    dup: dict[str, object] = {"article_id": "grok:r1#1", "status": "posted"}

    _persist_article_outcomes(
        outcomes=[dup, delivered],
        articles_by_id={"grok:r1#1": art},
        dedup_repo=repo,
        run_id=run_id,
    )

    with repo._connect() as conn:
        rows = conn.execute(
            "SELECT posted_channel FROM articles WHERE article_id=?", ("grok:r1#1",)
        ).fetchall()
    assert [r[0] for r in rows] == ["watch"]


def test_cleanup_plan_deletes_sibling_rows_and_nulls_orphans(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "cleanup_self_dup",
        Path(__file__).resolve().parents[2] / "scripts/cleanup_self_duplicate_rows.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    repo = RunHistoryRepository(db_path=tmp_path / "t.db")
    run_id = repo.start_run(RunRecord(started_at=NOW, pipeline="x", dry_run=False))
    from src.storage.records import ArticleRecord

    def add(aid: str, **kw: object) -> None:
        repo.add_article(
            ArticleRecord(run_id=run_id, article_id=aid, title="t", url="u", feed_title="f",
                          status="posted", **kw)  # type: ignore[arg-type]
        )  # fmt: skip

    add("a", posted_channel="watch")
    add("a", duplicate_of="a")
    add("b", duplicate_of="b")
    add("c", duplicate_of="a")

    delete_ids, null_ids = mod.plan(repo)
    assert len(delete_ids) == 1 and len(null_ids) == 1
    backup = mod.apply(repo, delete_ids, null_ids, "t")

    with repo._connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        selfref = conn.execute(
            "SELECT COUNT(*) FROM articles WHERE duplicate_of=article_id"
        ).fetchone()[0]
        bk = conn.execute(f"SELECT COUNT(*) FROM {backup}").fetchone()[0]
    assert (n, selfref, bk) == (3, 0, 2)


def test_get_articles_by_ids_prefers_delivered_row(tmp_path: Path) -> None:
    from src.storage.records import ArticleRecord

    repo = RunHistoryRepository(db_path=tmp_path / "t.db")
    run_id = repo.start_run(RunRecord(started_at=NOW, pipeline="x", dry_run=False))

    def add(**kw: object) -> None:
        repo.add_article(
            ArticleRecord(run_id=run_id, article_id="a", title="t", url="u", feed_title="f",
                          status="posted", **kw)  # type: ignore[arg-type]
        )  # fmt: skip

    add(posted_channel="watch")
    add(duplicate_of="a")  # 後から書かれた自己参照の行

    latest = repo.get_articles_by_ids(["a"])["a"]
    chosen = repo.get_articles_by_ids(["a"], prefer_delivered=True)["a"]

    assert latest.duplicate_of == "a"  # 従来の規則 (最新) では重複扱いになる
    assert chosen.posted_channel == "watch" and chosen.duplicate_of is None
