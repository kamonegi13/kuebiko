"""Step A3 (1A / C1・C2・C3): Tier0 公開面安全フィルタ・切替時刻・パージ世代の結線テスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.export.public_safety_query import (
    PUBLIC_SAFE_HEADER,
    bump_public_purge_epoch,
    clear_purge_epoch_cache,
    is_article_public_safe,
    is_event_public_safe,
    is_public_safe_request,
    public_purge_epoch,
    require_public_suppressed,
)
from src.storage.article_victims_store import ArticleVictimRow, upsert_article_victims
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord


def _seed(
    repo: RunHistoryRepository,
    *,
    aid: str,
    title: str,
    category: str = "breach",
    feed_title: str = "SecurityNews",
    created_at: datetime,
    public_suppressed: int = 0,
    checked_at: str = "",
) -> None:
    run_id = repo.start_run(
        RunRecord(started_at=created_at, pipeline="test", dry_run=False, triggered_by="manual")
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=aid,
            title=title,
            url=f"https://example.com/{aid}",
            feed_title=feed_title,
            importance="high",
            category=category,
            status="posted",
            posted_channel="alert",
            summary=f"Summary mentioning {title}",
            published_at=created_at,
            created_at=created_at,
        )
    )
    with repo._connect() as conn:
        conn.execute(
            "UPDATE articles SET public_suppressed = ?, victim_record_checked_at = ? "
            "WHERE article_id = ?",
            (public_suppressed, checked_at, aid),
        )


class TestPublicSafetyCutoverAndSuppression:
    def test_require_public_suppressed_raises_when_column_missing(self) -> None:
        assert require_public_suppressed({"public_suppressed": 0}) == 0
        assert require_public_suppressed({"public_suppressed": 1}) == 1
        with pytest.raises(KeyError):
            require_public_suppressed({"article_id": "a1"})

    def test_pre_and_post_cutover_rules_by_ingestion_time(self, tmp_path: Path) -> None:
        repo = RunHistoryRepository(tmp_path / "cutover.db")
        t_pre = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
        t_gate = "2026-12-31T00:00:00+00:00"
        t_post = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)

        # 切替前の通常被害記事 (article_victims 未充填): 公開可 (既存履歴が消えない)
        _seed(repo, aid="pre-legit", title="Pre breach", created_at=t_pre)
        # 抑止記事: 常に非公開
        _seed(repo, aid="pre-sup", title="Suppressed canary", created_at=t_pre, public_suppressed=1)
        # Grok / ransomware.live: 常に非公開
        _seed(repo, aid="grok-1", title="Grok post", feed_title="grok", created_at=t_pre)
        _seed(repo, aid="rw-1", title="RW claim", feed_title="ransomware.live", created_at=t_pre)

        # 切替後の未検査被害記事: 公開保留 (実名の先行露出 0 件!)
        _seed(repo, aid="post-unchecked", title="New breach unchecked", created_at=t_post)
        # 切替後の no_victim 記事: checked_at 空でも公開可 (Opus C2)
        _seed(repo, aid="post-novic", title="Malware deep dive", created_at=t_post)
        with repo._connect() as conn:
            conn.execute(
                "INSERT INTO article_severity_axes "
                "(article_id, scope, impact, confirmation, magnitude, exploitation, actor, "
                " target, model, created_at) "
                "VALUES ('post-novic', 'no_victim', 'none', 'none', 'unknown', 'none', "
                " 'unknown', 'none', 'm', ?)",
                (t_post.isoformat(),),
            )
        # 切替後の検査済み 0-victim 記事: 正当な解析記事なので公開可 (Opus C2)
        _seed(
            repo,
            aid="post-zero-vic",
            title="Zero victim analysis",
            created_at=t_post,
            checked_at=t_post.isoformat(),
        )
        # 切替後の検査済み claimed_only のみ: 非公開
        _seed(
            repo,
            aid="post-claimed",
            title="UnconfirmedOrg claimed",
            created_at=t_post,
            checked_at=t_post.isoformat(),
        )
        upsert_article_victims(
            repo,
            "post-claimed",
            [ArticleVictimRow("post-claimed", 0, "UnconfirmedOrg", confirmation="claimed_only")],
        )
        # 切替後の検査済み confirmed あり: 公開可
        _seed(
            repo,
            aid="post-confirmed",
            title="ConfirmedOrg breach",
            created_at=t_post,
            checked_at=t_post.isoformat(),
        )
        upsert_article_victims(
            repo,
            "post-confirmed",
            [ArticleVictimRow("post-confirmed", 0, "ConfirmedOrg", confirmation="confirmed")],
        )

        assert is_article_public_safe(repo, "pre-legit", gate_since=t_gate) is True
        assert is_article_public_safe(repo, "pre-sup", gate_since=t_gate) is False
        assert is_article_public_safe(repo, "grok-1", gate_since=t_gate) is False
        assert is_article_public_safe(repo, "rw-1", gate_since=t_gate) is False
        assert is_article_public_safe(repo, "post-unchecked", gate_since=t_gate) is False
        assert is_article_public_safe(repo, "post-novic", gate_since=t_gate) is True
        assert is_article_public_safe(repo, "post-zero-vic", gate_since=t_gate) is True
        assert is_article_public_safe(repo, "post-claimed", gate_since=t_gate) is False
        assert is_article_public_safe(repo, "post-confirmed", gate_since=t_gate) is True

    def test_event_with_suppressed_member_is_hidden_and_unconfirmed_name_scrubbed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.ui.api import public_news

        repo = RunHistoryRepository(tmp_path / "pub.db")
        now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
        _seed(repo, aid="a-ok", title="ConfirmedCorp and SecretUnconfirmed breach", created_at=now)
        _seed(
            repo,
            aid="a-sup",
            title="CANARY_SUPPRESSED_ORG breach",
            created_at=now,
            public_suppressed=1,
        )
        upsert_article_victims(
            repo,
            "a-ok",
            [
                ArticleVictimRow("a-ok", 0, "ConfirmedCorp", confirmation="confirmed"),
                ArticleVictimRow("a-ok", 1, "SecretUnconfirmed", confirmation="possible"),
            ],
        )
        repo.create_event_item(
            item_id="ev-ok",
            origin="live",
            importance="high",
            first_reported_at=now,
            last_reported_at=now,
            independent_sources=1,
        )
        repo.add_event_member(
            item_id="ev-ok",
            article_id="a-ok",
            joined_at=now,
            contributed_new_facts=True,
            join_signal="seed",
        )
        repo.create_event_item(
            item_id="ev-sup",
            origin="live",
            importance="high",
            first_reported_at=now,
            last_reported_at=now,
            independent_sources=1,
        )
        repo.add_event_member(
            item_id="ev-sup",
            article_id="a-sup",
            joined_at=now,
            contributed_new_facts=True,
            join_signal="seed",
        )

        assert is_event_public_safe(repo, "ev-ok") is True
        assert is_event_public_safe(repo, "ev-sup") is False

        monkeypatch.setattr(public_news, "_repo", lambda: repo)
        app = FastAPI()
        app.include_router(public_news.public_news_api)
        client = TestClient(app)

        r_list = client.get("/api/v1/public/news")
        assert r_list.status_code == 200
        assert r_list.headers.get(PUBLIC_SAFE_HEADER) == "1"
        body_text = r_list.text
        assert "CANARY_SUPPRESSED_ORG" not in body_text
        assert "SecretUnconfirmed" not in body_text
        assert "ConfirmedCorp" in body_text

        # 抑止事象の直リンクも 404
        assert client.get("/api/v1/public/news/ev-sup").status_code == 404
        # 未確認組織名での検索は 0 件 (存在推測オラクル防止)
        r_search = client.get("/api/v1/public/news?search=SecretUnconfirmed")
        assert r_search.json()["items"] == []

    def test_anonymous_readonly_forces_public_safe_and_purge_epoch_bumps(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("READ_ONLY", "1")
        anon_req = SimpleNamespace(
            query_params={},
            state=SimpleNamespace(authenticated=False, auth_available=True),
        )
        authed_req = SimpleNamespace(
            query_params={},
            state=SimpleNamespace(authenticated=True, auth_available=True),
        )
        assert is_public_safe_request(anon_req) is True  # type: ignore[arg-type]
        assert is_public_safe_request(authed_req) is False  # type: ignore[arg-type]

        clear_purge_epoch_cache()
        db = tmp_path / "ep.db"
        RunHistoryRepository(db)
        e0 = public_purge_epoch(db_path=db)
        e1 = bump_public_purge_epoch(db_path=db)
        assert e1 == e0 + 1
        assert public_purge_epoch(db_path=db) == e1
        clear_purge_epoch_cache()

    def test_export_mirror_get_fails_closed_without_public_safe_header(self) -> None:
        import scripts.export_mirror as em

        class _FakeResp:
            def __init__(self, headers: dict[str, str]) -> None:
                self.headers = headers

            def raise_for_status(self) -> None:
                pass

            def json(self) -> dict[str, Any]:
                return {"articles": []}

        class _FakeClient:
            def __init__(self, hdrs: dict[str, str]) -> None:
                self._hdrs = hdrs

            def get(self, path: str, params: Any = None) -> _FakeResp:
                assert params is not None and params.get("public_safe") == "1"
                return _FakeResp(self._hdrs)

        c_missing: Any = _FakeClient({})
        c_ok: Any = _FakeClient({PUBLIC_SAFE_HEADER: "1"})
        with pytest.raises(RuntimeError, match="X-Public-Safe-Applied"):
            em._get(c_missing, "/api/v1/articles", require_public_safe=True)
        assert em._get(c_ok, "/api/v1/articles", require_public_safe=True) == {"articles": []}
