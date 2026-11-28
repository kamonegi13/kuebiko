"""配信直前の重複判定の根の厳格化 (2026-11-28、``src/cti/dedup_strict.py``) のテスト。

監査 P1 (victim_org 層が委託先・子会社・一覧の掲載組織で抑止) と P2 (抑止された記事が
次の記事の根になり、事象ごと配信されない連鎖) の型を固定する。実名は使わない。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.cti.dedup_strict import (
    DedupStrictOptions,
    clean_victims,
    forget_roots,
    primary_options,
    primary_victims_match,
    shadow_options,
)
from src.cti.identity_dedup import (
    check_cve_duplicate,
    check_dedup_key_duplicate,
    check_pre_post_dedup,
    check_victim_org_duplicate,
)
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.tools.discord_publisher import BriefingMessage

STRICT = DedupStrictOptions(root_delivered=True, victim_primary=True)
PRIMARY_ONLY = DedupStrictOptions(victim_primary=True)
DELIVERED_ONLY = DedupStrictOptions(root_delivered=True)


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "dedup_strict.db")


def _seed(
    repo: RunHistoryRepository,
    article_id: str,
    *,
    victims: tuple[str, ...] = (),
    channel: str | None = "alert",
    dedup_key: str | None = None,
    hours_ago: float = 1.0,
    kind: str | None = None,
) -> None:
    run_id = repo.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="x", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            title=f"prior {article_id}",
            url=f"https://example.com/{article_id}",
            status="posted",
            category="breach",
            posted_channel=channel,
            dedup_key=dedup_key,
            created_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        )
    )
    if victims:
        repo.add_article_entities(article_id, [("victim_org", v) for v in victims])
    if kind:
        repo.set_article_kind(article_id, kind, "test")


def _msg(victims: list[str], *, dedup_key: str | None = None, title: str = "t") -> BriefingMessage:
    meta: dict[str, Any] = {"victim_orgs": victims}
    if dedup_key:
        meta["dedup_key"] = dedup_key
    return BriefingMessage(
        title=title, importance="medium", category="breach", summary="s", metadata=meta
    )


class TestPrimaryVictimsMatch:
    def test_primary_vs_primary_matches(self) -> None:
        assert primary_victims_match(["A社"], ["a社 "], None)

    def test_contractor_in_second_position_does_not_match(self) -> None:
        # 新しい記事 = 被害組織 B (委託先 C 経由)、根 = 委託先 C 自身の事案
        assert not primary_victims_match(["B社", "委託先C"], ["委託先C"], None)

    def test_listing_never_matches(self) -> None:
        assert not primary_victims_match(["A"], ["A", "B", "C"], None)
        assert not primary_victims_match(["A", "B", "C"], ["A"], None)

    @pytest.mark.parametrize("kind", ["roundup", "stats"])
    def test_roundup_or_stats_root_never_matches(self, kind: str) -> None:
        assert not primary_victims_match(["A"], ["A"], kind)

    def test_clean_victims_drops_blank_and_duplicates(self) -> None:
        assert clean_victims([" A ", "", "a", "B"]) == ["A", "B"]
        assert clean_victims("A") == []


class TestVictimPrimaryGate:
    def test_contractor_name_no_longer_suppresses_other_victim(
        self, repo: RunHistoryRepository
    ) -> None:
        # 根 = 委託先経由の別の被害組織 X の記事 (配信済み)
        _seed(repo, "root", victims=("被害組織X", "委託先C"))
        msg = _msg(["被害組織Y", "委託先C"])

        old = check_victim_org_duplicate(msg=msg, art_id="new", channel="alert", dedup_repo=repo)
        new = check_victim_org_duplicate(
            msg=msg, art_id="new", channel="alert", dedup_repo=repo, options=PRIMARY_ONLY
        )

        assert old is not None  # 従来は委託先の名前で抑止していた
        assert new is None

    def test_subsidiary_root_does_not_suppress_parent(self, repo: RunHistoryRepository) -> None:
        # 根 = 子会社自身の漏えい。新しい記事 = 親会社の漏えい (本文で子会社に言及)
        _seed(repo, "root", victims=("子会社S",))
        msg = _msg(["親会社P", "子会社S"])

        assert (
            check_victim_org_duplicate(
                msg=msg, art_id="new", channel="alert", dedup_repo=repo, options=PRIMARY_ONLY
            )
            is None
        )

    def test_same_primary_victim_still_suppressed(self, repo: RunHistoryRepository) -> None:
        _seed(repo, "root", victims=("被害組織X", "委託先C"))
        msg = _msg(["被害組織X"])

        result = check_victim_org_duplicate(
            msg=msg, art_id="new", channel="alert", dedup_repo=repo, options=PRIMARY_ONLY
        )

        assert result is not None
        assert result.prior_article_id == "root"

    def test_older_matching_root_is_found_behind_newer_non_matching(
        self, repo: RunHistoryRepository
    ) -> None:
        _seed(repo, "older", victims=("被害組織X",), hours_ago=5)
        _seed(repo, "newer", victims=("別組織", "被害組織X"), hours_ago=1)

        result = check_victim_org_duplicate(
            msg=_msg(["被害組織X"]),
            art_id="new",
            channel="alert",
            dedup_repo=repo,
            options=PRIMARY_ONLY,
        )

        assert result is not None
        assert result.prior_article_id == "older"

    def test_monthly_series_root_with_many_orgs_does_not_suppress(
        self, repo: RunHistoryRepository
    ) -> None:
        _seed(repo, "series", victims=("A", "B", "被害組織X", "D"))
        msg = _msg(["被害組織X"])

        assert (
            check_victim_org_duplicate(
                msg=msg, art_id="new", channel="alert", dedup_repo=repo, options=PRIMARY_ONLY
            )
            is None
        )

    def test_stats_root_does_not_suppress(self, repo: RunHistoryRepository) -> None:
        _seed(repo, "stats", victims=("被害組織X",), kind="stats")

        assert (
            check_victim_org_duplicate(
                msg=_msg(["被害組織X"]),
                art_id="new",
                channel="alert",
                dedup_repo=repo,
                options=PRIMARY_ONLY,
            )
            is None
        )


class TestRootDelivered:
    def test_undelivered_victim_root_does_not_suppress(self, repo: RunHistoryRepository) -> None:
        # 誤って抑止された記事 (posted_channel=NULL) が次の記事の根になる連鎖
        _seed(repo, "suppressed", victims=("被害組織X",), channel=None)
        msg = _msg(["被害組織X"])

        old = check_victim_org_duplicate(msg=msg, art_id="new", channel="watch", dedup_repo=repo)
        new = check_victim_org_duplicate(
            msg=msg, art_id="new", channel="watch", dedup_repo=repo, options=DELIVERED_ONLY
        )

        assert old is not None
        assert new is None

    def test_undelivered_dedup_key_root_does_not_suppress(self, repo: RunHistoryRepository) -> None:
        _seed(repo, "suppressed", channel=None, dedup_key="k1")

        result = check_dedup_key_duplicate(
            msg=_msg([], dedup_key="k1"),
            art_id="new",
            channel="watch",
            dedup_repo=repo,
            cross_channel_seen_keys={},
            options=DELIVERED_ONLY,
        )

        assert result is None

    def test_undelivered_cve_root_does_not_suppress(self, repo: RunHistoryRepository) -> None:
        _seed(repo, "suppressed", channel=None, dedup_key="cve-2026-1234")

        result = check_cve_duplicate(
            msg=_msg([], title="CVE-2026-1234 exploited"),
            art_id="new",
            channel="vuln",
            dedup_repo=repo,
            cross_channel_seen_cves={},
            options=DELIVERED_ONLY,
        )

        assert result is None

    def test_delivered_root_still_suppresses(self, repo: RunHistoryRepository) -> None:
        _seed(repo, "delivered", channel="watch", dedup_key="k1")

        result = check_pre_post_dedup(
            msg=_msg([], dedup_key="k1"),
            art_id="new",
            channel="watch",
            dedup_repo=repo,
            article=None,
            cross_channel_seen_keys={},
            cross_channel_seen_cves={},
            options=STRICT,
        )

        assert result is not None
        assert result.prior_article_id == "delivered"


class TestForgetRoots:
    def test_keys_registered_by_suppressed_article_are_forgotten(self) -> None:
        seen = {"k1": "a1", "k2": "a2", "k3": "a1"}

        forget_roots(seen, "a1")

        assert seen == {"k2": "a2"}

    def test_set_form_is_left_alone(self) -> None:
        seen = {"k1"}

        forget_roots(seen, "a1")

        assert seen == {"k1"}


class TestFlags:
    def test_default_is_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("DEDUP_VICTIM_PRIMARY", raising=False)
        monkeypatch.delenv("DEDUP_ROOT_DELIVERED", raising=False)

        assert primary_options().is_default
        assert shadow_options() is None

    def test_shadow_computes_but_does_not_apply(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEDUP_VICTIM_PRIMARY", "shadow")
        monkeypatch.setenv("DEDUP_ROOT_DELIVERED", "shadow")

        assert primary_options().is_default
        assert shadow_options() == STRICT

    def test_on_applies_and_needs_no_shadow(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEDUP_VICTIM_PRIMARY", "1")
        monkeypatch.setenv("DEDUP_ROOT_DELIVERED", "1")

        assert primary_options() == STRICT
        assert shadow_options() is None
