"""台帳の上流の修正 (seed strict / assign strong anchor) のテスト。"""

from __future__ import annotations

import pytest

from src.assessment.assign_strong_anchor import should_drop_assignment, strong_anchor_blocks
from src.assessment.assignment import ArticleKeys, SituationKeys
from src.assessment.name_relevance import article_names, is_relevant, matched_names, normalize_name
from src.assessment.situation_store import SituationRow
from src.cti.roundup_detector import is_roundup_article
from src.synthesis.grounded.clustering import (
    expand_claim_sources,
    is_proper_token,
    strict_token_match,
)


class TestRoundupSsot:
    def test_title_kind_category(self) -> None:
        assert is_roundup_article("週刊セキュリティニュース")
        assert is_roundup_article("普通の題", kind="roundup")
        assert is_roundup_article("普通の題", category="recap")
        assert not is_roundup_article("A社で不正アクセス", kind="incident", category="breach")


class TestStrictTokens:
    def test_generic_only_overlap_rejected(self) -> None:
        assert not strict_token_match({"不正アクセス", "情報"})

    def test_proper_token_accepted(self) -> None:
        assert strict_token_match({"不正アクセス", "アララ"})
        assert is_proper_token("アララ")
        assert not is_proper_token("ab")

    def test_two_specific_accepted(self) -> None:
        assert strict_token_match({"物流", "倉庫"})

    def test_single_overlap_rejected(self) -> None:
        assert not strict_token_match({"アララ"})


def _expand() -> list[str]:
    pool: list[dict[str, object]] = [
        {"article_id": "s", "title": "甲社で不正アクセス 情報漏洩の可能性"},
        {"article_id": "x", "title": "乙社で不正アクセス 情報漏洩を公表"},
        {"article_id": "r", "title": "週刊ダイジェスト 甲社で不正アクセス 情報漏洩"},
    ]
    return expand_claim_sources(
        claim_text="甲社で不正アクセス 情報漏洩",
        seed_ids=("s",),
        pool=pool,
        entities_by_id={},
        max_sources=8,
    )


def test_seed_strict_drops_generic_and_roundup() -> None:
    assert _expand() == ["s"]


def test_seed_strict_excludes_many_victim_orgs() -> None:
    pool: list[dict[str, object]] = [
        {"article_id": "s", "title": "a"},
        {"article_id": "m", "title": "b"},
    ]
    ents = {"s": {"cve:CVE-1"}, "m": {"cve:CVE-1", "victim_org:a", "victim_org:b", "victim_org:c"}}
    out = expand_claim_sources(
        claim_text="x", seed_ids=("s",), pool=pool, entities_by_id=ents, max_sources=5
    )
    assert out == ["s"]


class TestNameRelevance:
    def test_kanji_org_and_product_match(self) -> None:
        names = article_names("日本学術振興会で不正アクセス", {"victim_org:日本学術振興会"})
        assert is_relevant(names, "日本学術振興会 のサーバに侵入")

    def test_corp_suffix_and_width_normalized(self) -> None:
        assert normalize_name("Acme Corp. （株）") == normalize_name("ACME")
        names = article_names("", {"victim_org:Acme Inc."})
        assert is_relevant(names, "ＡＣＭＥ で漏えい")

    def test_generic_and_short_names_ignored(self) -> None:
        names = article_names("不正アクセス 情報 漏洩", {"victim_org:ab", "actor:Japan"})
        assert names == frozenset()

    def test_matched_names_drops_substrings(self) -> None:
        assert matched_names({"apt41", "apt"}, "apt41 campaign") == ("apt41",)


def _sit(domain: str, strong: frozenset[str] = frozenset()) -> SituationKeys:
    row = SituationRow(
        situation_id="s1",
        title="t",
        domain=domain,
        status="active",
        anchors=strong,
        pir_ids=(),
        opened_at="2026-11-01",
        last_evidence_at="2026-11-01",
    )
    return SituationKeys(
        row=row, strong=strong, nations=frozenset(), tokens=frozenset(), claim_type=""
    )


def _art(strong: frozenset[str] = frozenset()) -> ArticleKeys:
    return ArticleKeys(
        article_id="a1",
        title="t",
        strong=strong,
        nations=frozenset(),
        tokens=frozenset(),
    )


class TestStrongAnchor:
    def test_decision(self) -> None:
        assert should_drop_assignment(rule="nation", domain="cyber_incident", shared_strong=())
        assert should_drop_assignment(rule="token", domain="cyber_incident", shared_strong=())
        assert not should_drop_assignment(rule="anchor", domain="cyber_incident", shared_strong=())
        assert not should_drop_assignment(rule="nation", domain="geopolitical", shared_strong=())
        assert not should_drop_assignment(rule="nation", domain="military", shared_strong=())
        assert not should_drop_assignment(
            rule="token", domain="cyber_incident", shared_strong=("cve:C",)
        )

    def test_blocks_weak_cyber_only(self) -> None:
        matched = (_sit("cyber_incident"), "nation")
        assert strong_anchor_blocks(matched, _art())
        assert not strong_anchor_blocks((_sit("geopolitical"), "nation"), _art())
        assert not strong_anchor_blocks(None, _art())

    def test_relevant_by_name_not_dropped(self) -> None:
        art = ArticleKeys(
            article_id="a1",
            title="WordPress プラグインの脆弱性",
            strong=frozenset(),
            nations=frozenset(),
            tokens=frozenset(),
        )
        row = _sit("cyber_incident").row
        sit = SituationKeys(
            row=SituationRow(**{**row.__dict__, "title": "WordPress の侵害"}),
            strong=frozenset(),
            nations=frozenset(),
            tokens=frozenset(),
        )
        assert not strong_anchor_blocks(
            (sit, "token"), art, entity_keys=["affected_product:WordPress"]
        )
        assert strong_anchor_blocks((_sit("cyber_incident"), "token"), art)

    def test_anchor_blocks_mismatched_victim_org_on_victim_scoped_situation(self) -> None:
        from src.assessment.assign_strong_anchor import StrongAnchorRun

        row = _sit("cyber_incident").row
        sit = SituationKeys(
            row=SituationRow(**{**row.__dict__, "title": "米国製造業のThermalex, Inc.が被害"}),
            strong=frozenset({"actor:safepay", "victim_org:Thermalex, Inc."}),
            nations=frozenset({"US"}),
            tokens=frozenset(),
        )
        run = StrongAnchorRun(claim_by_sid={row.situation_id: "Thermalex, Inc. に関する調査"})
        unrelated = _art(frozenset({"actor:safepay", "victim_org:kokensha.jp"}))
        assert strong_anchor_blocks((sit, "anchor"), unrelated, run=run)
        # 表記ゆれ (Inc. -> Corp.) や CVE 共有は止めない
        same_org = _art(frozenset({"actor:safepay", "victim_org:Thermalex Corp."}))
        assert not strong_anchor_blocks((sit, "anchor"), same_org, run=run)
        same_cve = _art(
            frozenset({"actor:safepay", "cve:CVE-2026-1", "victim_org:kokensha.jp"})
        )
        sit_with_cve = SituationKeys(
            row=sit.row,
            strong=sit.strong | {"cve:CVE-2026-1"},
            nations=sit.nations,
            tokens=sit.tokens,
        )
        assert not strong_anchor_blocks((sit_with_cve, "anchor"), same_cve, run=run)
        # アクター全体の動向状況 (題に victim_org が無い) は止めない
        actor_sit = SituationKeys(
            row=SituationRow(**{**row.__dict__, "title": "ランサムウェア集団 SafePay の活動拡大"}),
            strong=sit.strong,
            nations=sit.nations,
            tokens=sit.tokens,
        )
        assert not strong_anchor_blocks((actor_sit, "anchor"), unrelated, run=run)


def test_seed_relevance_before_roundup_exclusion() -> None:
    pool: list[dict[str, object]] = [
        {"article_id": "s", "title": "アララ で不正アクセス"},
        {"article_id": "m", "title": "週刊ダイジェスト アララ 大阪市"},
    ]
    ents = {
        "s": {"victim_org:アララ"},
        "m": {"victim_org:アララ", "victim_org:大阪市", "victim_org:新潟市"},
    }
    out = expand_claim_sources(
        claim_text="アララで不正アクセス",
        seed_ids=("s",),
        pool=pool,
        entities_by_id=ents,
        max_sources=5,
    )
    assert "m" in out  # 固有名の一致を、まとめ・多数の被害組織の除外より先に見る


class TestFailuresNeverRaise:
    """判定の失敗は台帳の run を落とさない。"""

    def test_strong_anchor_failure_falls_back(self) -> None:
        from unittest.mock import MagicMock

        store = MagicMock()
        store.latest_revision.side_effect = RuntimeError("db down")
        assert not strong_anchor_blocks((_sit("cyber_incident"), "token"), _art(), store=store)

    def test_claim_cached_per_situation(self) -> None:
        from unittest.mock import MagicMock

        from src.assessment.assign_strong_anchor import StrongAnchorRun

        store = MagicMock()
        store.latest_revision.return_value = None
        run = StrongAnchorRun(store)
        for _ in range(3):
            strong_anchor_blocks((_sit("cyber_incident"), "token"), _art(), run=run)
        assert store.latest_revision.call_count == 1
        provided = StrongAnchorRun(store, {"s1": "x"})
        provided.claim("s1")
        assert store.latest_revision.call_count == 1

    def test_cyber_domain_ssot(self) -> None:
        from src.synthesis.grounded.hypotheses import is_cyber_domain

        assert is_cyber_domain("technology") and is_cyber_domain("information")
        assert is_cyber_domain("cyber_ops") and not is_cyber_domain("military")
        assert should_drop_assignment(rule="token", domain="technology", shared_strong=())

    def test_seed_strict_failure_falls_back(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import src.synthesis.grounded.clustering as c

        def boom(*_a: object, **_k: object) -> bool:
            raise RuntimeError("x")

        monkeypatch.setattr(c, "_strict_keeps", boom)
        assert "x" in _expand()


def test_roundup_kind_single_source() -> None:
    from src.cti import roundup_detector
    from src.eventnews.models import ROUNDUP_KIND

    assert roundup_detector.is_roundup_article("x", kind=ROUNDUP_KIND)
