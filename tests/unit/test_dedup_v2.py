"""src.cti.dedup_v2 / identity_dedup の 11-28 追加分 (P13: 同じ事案の別媒体の二重配信)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.cti.dedup_v2 import normalize_org, org_keys
from src.cti.identity_dedup import check_victim_org_duplicate
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.tools.discord_publisher import BriefingMessage


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "dedup_v2.db")


def _msg(
    *,
    category: str = "breach",
    iocs: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> BriefingMessage:
    return BriefingMessage(
        title="t",
        importance="medium",
        category=category,
        summary="s",
        iocs=iocs or [],
        metadata=metadata or {},
    )


def _seed(
    repo: RunHistoryRepository,
    article_id: str,
    *,
    orgs: list[str] | None = None,
    cves: list[str] | None = None,
    kind: str | None = None,
    hours_ago: float = 1.0,
    seconds_extra: int = 0,
) -> None:
    run_id = repo.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="x", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            title=f"title {article_id}",
            url=f"https://example.com/{article_id}",
            status="posted",
            category="breach",
            posted_channel="japan_watch",
            created_at=datetime.now(UTC) - timedelta(hours=hours_ago, seconds=-seconds_extra),
        )
    )
    if orgs:
        repo.add_article_entities(article_id, [("victim_org", o) for o in orgs])
    if cves:
        repo.add_article_entities(article_id, [("cve", c) for c in cves])
    if kind:
        repo.set_article_kind(article_id, kind, "test")


class TestNormalizeOrg:
    def test_corporate_form_prefix_and_suffix_are_equal(self) -> None:
        assert normalize_org("Example商事株式会社") == normalize_org("Example商事")
        assert normalize_org("株式会社 Example商事") == normalize_org("Example商事")

    def test_different_orgs_stay_different(self) -> None:
        assert normalize_org("Example商事") != normalize_org("Example商事マネジメント")

    def test_only_corporate_form_is_kept_as_is(self) -> None:
        assert normalize_org("株式会社") == "株式会社"

    def test_org_keys_drops_duplicates(self) -> None:
        assert org_keys(["Foo株式会社", "Foo", " "]) == ["foo"]


class TestVictimOrgV2:
    def test_flag_off_keeps_legacy_exact_match(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("DEDUP_VICTIM_ORG_V2", raising=False)
        _seed(repo, "prev", orgs=["Example商事株式会社"])
        msg = _msg(metadata={"victim_orgs": ["Example商事"]})
        assert (
            check_victim_org_duplicate(msg=msg, art_id="new", channel="c", dedup_repo=repo) is None
        )

    def test_on_matches_across_corporate_form(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEDUP_VICTIM_ORG_V2", "1")
        _seed(repo, "prev", orgs=["Example商事株式会社"])
        msg = _msg(metadata={"victim_orgs": ["Example商事"]})
        res = check_victim_org_duplicate(msg=msg, art_id="new", channel="c", dedup_repo=repo)
        assert res is not None
        assert res.prior_article_id == "prev"

    def test_shadow_delivers_but_keeps_legacy_decision(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEDUP_VICTIM_ORG_V2", "shadow")
        _seed(repo, "prev", orgs=["Example商事株式会社"])
        msg = _msg(metadata={"victim_orgs": ["Example商事"]})
        assert (
            check_victim_org_duplicate(msg=msg, art_id="new", channel="c", dedup_repo=repo) is None
        )

    def test_roundup_prior_is_skipped_to_find_real_root(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEDUP_VICTIM_ORG_V2", "1")
        _seed(repo, "real", orgs=["Example Hosting"], hours_ago=8)
        _seed(repo, "roundup", orgs=["Example Hosting"], kind="roundup", hours_ago=7.9)
        msg = _msg(metadata={"victim_orgs": ["Example Hosting"]})
        res = check_victim_org_duplicate(msg=msg, art_id="new", channel="c", dedup_repo=repo)
        assert res is not None
        assert res.prior_article_id == "real"

    def test_only_roundup_prior_is_not_a_root(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEDUP_VICTIM_ORG_V2", "1")
        _seed(repo, "roundup", orgs=["Example Hosting"], kind="roundup")
        msg = _msg(metadata={"victim_orgs": ["Example Hosting"]})
        assert (
            check_victim_org_duplicate(msg=msg, art_id="new", channel="c", dedup_repo=repo) is None
        )

    def test_same_run_second_article_is_suppressed(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEDUP_VICTIM_ORG_V2", "1")
        seen: dict[str, str] = {}
        first = _msg(metadata={"victim_orgs": ["Example Agency"]})
        second = _msg(metadata={"victim_orgs": ["Example Agency"]})
        r1 = check_victim_org_duplicate(
            msg=first, art_id="a1", channel="c", dedup_repo=repo, seen_victim_orgs=seen
        )
        r2 = check_victim_org_duplicate(
            msg=second, art_id="a2", channel="c", dedup_repo=repo, seen_victim_orgs=seen
        )
        assert r1 is None
        assert r2 is not None
        assert r2.prior_article_id == "a1"

    def test_leak_listing_with_many_orgs_is_not_remembered(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEDUP_VICTIM_ORG_V2", "1")
        seen: dict[str, str] = {}
        many = _msg(metadata={"victim_orgs": [f"Org{i}" for i in range(10)]})
        check_victim_org_duplicate(
            msg=many, art_id="a1", channel="c", dedup_repo=repo, seen_victim_orgs=seen
        )
        assert seen == {}

    def test_non_incident_category_is_ignored(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEDUP_VICTIM_ORG_V2", "1")
        _seed(repo, "prev", orgs=["Example Hosting"])
        msg = _msg(category="advisory", metadata={"victim_orgs": ["Example Hosting"]})
        assert (
            check_victim_org_duplicate(msg=msg, art_id="new", channel="c", dedup_repo=repo) is None
        )
