"""Tests for s27 zero-retrain structural gates (default-off, fail-open, shared article_scope)."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.assessment.detect_decompose import WrittenClaim, decompose_candidates
from src.cti.ci_posture import (
    is_brand_impersonation,
    is_nonthreat_mishap,
    is_survey_or_statistics,
)
from src.cti.importance_v2 import build_inputs, derive_severity, is_recovery_only
from src.cti.vuln_notability import is_subject
from src.eventnews.article_scope import ArticleScope, lookup_scopes_from_conn
from src.ui.services.jp_ci_board import _collect_article_buckets
from src.ui.services.vuln_notability_query import build_evidences


class TestCiPostureSignals:
    def test_survey_prefers_scope_and_kind_with_fallback(self) -> None:
        assert is_survey_or_statistics("通常の見出し", event_kind="stats") is True
        assert is_survey_or_statistics("MTSA 規制の解説", scope="none") is True
        # Real intrusion headline is protected even if scope says none
        assert is_survey_or_statistics("調査結果: A社から顧客情報流出", scope="none") is False
        # Single scope overrides noisy survey regex
        assert is_survey_or_statistics("A社の調査結果を発表", scope="single") is False
        # Fallback when scope is absent
        assert is_survey_or_statistics("2026年 サイバー実態調査") is True
        assert is_survey_or_statistics("A社への不正アクセス") is False

    def test_mishap_checks_summary_actor_and_category(self) -> None:
        title = "A社で顧客データの誤公開が発生"
        assert is_nonthreat_mishap(title) is True
        assert is_nonthreat_mishap(title, summary="不正アクセス後の設定変更によるもの") is False
        assert is_nonthreat_mishap(title, actor="state") is False
        assert is_nonthreat_mishap(title, category="ransomware") is False

    def test_brand_impersonation_checks_summary_and_impact(self) -> None:
        title = "A社を装う偽サイトに注意"
        assert is_brand_impersonation(title) is True
        assert is_brand_impersonation(title, summary="社内システムへの侵入と漏えいを確認") is False
        assert is_brand_impersonation(title, impact="data_leak") is False
        assert is_brand_impersonation(title, victim_harm=True) is False


class TestImportanceRecoverySummary:
    def test_is_recovery_only_protects_new_harm_in_summary(self) -> None:
        title = "A社システムが復旧完了"
        assert is_recovery_only(title) is True
        assert is_recovery_only(title, summary="復旧作業中に新たに顧客情報の流出が判明") is False
        assert (
            is_recovery_only(
                title,
                summary="業務システムが再開した",
                axes={"confirmation": "confirmed", "impact": "data_leak"},
            )
            is False
        )
        assert is_recovery_only(title, summary="通常どおり再開した") is True

    def test_derive_severity_respects_flag(self, monkeypatch: pytest.MonkeyPatch) -> None:
        inp = build_inputs(
            category="breach",
            article_type="incident",
            axes={"confirmation": "confirmed", "impact": "data_leak", "scope": "single"},
            cves=(),
            kev=frozenset(),
            year=2026,
            victim_country="JP",
            involved_countries=(),
            mentioned_countries=(),
            sir_ids=(),
            text="test",
            title="A社システムが復旧完了",
            summary="新たに1万件の流出が判明",
        )
        monkeypatch.delenv("IMPORTANCE_RECOVERY_SUMMARY_V2", raising=False)
        assert derive_severity(inp) == (None, "recovery_only")
        monkeypatch.setenv("IMPORTANCE_RECOVERY_SUMMARY_V2", "1")
        sev, basis = derive_severity(inp)
        assert sev is not None and basis != "recovery_only"


class TestVulnNotabilityScope:
    def test_is_subject_handles_all_scopes(self) -> None:
        assert not is_subject(
            "CVE-2026-1111", "CVE-2026-1111 を悪用", n_cves=2, is_roundup=False, scope="multi"
        )
        assert not is_subject(
            "CVE-2026-1111", "CVE-2026-1111 の解説", n_cves=1, is_roundup=False, scope="none"
        )
        assert is_subject(
            "CVE-2026-1111", "CVE-2026-1111 を修正", n_cves=3, is_roundup=True, scope="bulletin"
        )
        assert is_subject(
            "CVE-2026-1111",
            "重大脆弱性を修正",
            n_cves=2,
            is_roundup=False,
            scope="single",
            summary="対象は CVE-2026-1111",
        )
        assert not is_subject(
            "CVE-2026-1111", "CVE-2026-1111 を修正", n_cves=2, is_roundup=True, scope="unknown"
        )


class TestDetectNonclaimGate:
    def test_skips_only_when_all_members_none_and_mode_one(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[tuple[str, ...]] = []

        async def writer(cluster: Any) -> WrittenClaim:
            calls.append(tuple(cluster))
            return WrittenClaim(claim="x", domain="tech", skip_reason="")

        async def run(mode: str, scope_map: dict[str, str]) -> Any:
            monkeypatch.setenv("DETECT_NONCLAIM_GATE", mode)
            return await decompose_candidates(
                candidate_ids=["a1", "a2"],
                ml_scores={"a1": 0.9, "a2": 0.8},
                strong_by_aid={"a1": frozenset(), "a2": frozenset()},
                items_by_aid={"a1": frozenset(), "a2": frozenset()},
                vec_by_aid=None,
                merge_for=lambda _c: None,
                write_claim=writer,
                enforce_grounding=True,
                scope_for=lambda _c: scope_map,
            )

        # Default off
        res_off = asyncio.run(run("0", {"a1": "none", "a2": "none"}))
        assert all(o.action == "open" for o in res_off.outcomes)
        # Shadow keeps opening but tags fidelity
        res_sh = asyncio.run(run("shadow", {"a1": "none", "a2": "single"}))
        by_id = {o.cluster[0]: o for o in res_sh.outcomes}
        assert by_id["a1"].action == "open"
        assert "non_claim:article_scope_none" in by_id["a1"].fidelity
        assert "non_claim:article_scope_none" not in by_id["a2"].fidelity
        # Mode 1 skips only all-none clusters
        res_on = asyncio.run(run("1", {"a1": "none", "a2": "single"}))
        by_id_on = {o.cluster[0]: o for o in res_on.outcomes}
        assert by_id_on["a1"].action == "skip"
        assert by_id_on["a1"].reason == "non_claim:article_scope_none"
        assert by_id_on["a2"].action == "open"


class TestConnAdaptersAndShadowModes:
    def test_lookup_scopes_from_conn_borrows_without_closing(self) -> None:
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("SELECT 1")
        # Missing table fail-opens cleanly and leaves connection open
        assert lookup_scopes_from_conn(con, ["a1"]) == {}
        assert con.execute("SELECT 42").fetchone()[0] == 42
        con.close()

    def test_ci_board_and_vuln_query_shadow_keep_legacy(self) -> None:
        row = {
            "article_id": "a1",
            "title": "東京電力で誤設定",
            "url": "https://x.example/a1",
            "importance": "medium",
            "category": "breach",
            "sector": "energy",
            "iso": "JP",
            "intent": None,
            "intent_confidence": None,
            "event_date": None,
            "feed_title": "f",
            "summary": "不正アクセスが発覚した",
            "status": "posted",
        }
        buckets_leg, nt_leg, _, _ = _collect_article_buckets([row], [], {}, frozenset())
        buckets_sh, nt_sh, _, _ = _collect_article_buckets(
            [row], [], {}, frozenset(), signals={"a1": {"actor": "state"}}, signal_mode="shadow"
        )
        buckets_on, nt_on, _, _ = _collect_article_buckets(
            [row], [], {}, frozenset(), signals={"a1": {"actor": "state"}}, signal_mode="1"
        )
        assert nt_leg == nt_sh
        assert sum(nt_leg.values()) >= 0
        assert buckets_leg == buckets_sh
        assert sum(nt_on.values()) == 0
        assert sum(len(v) for s in buckets_on.values() for v in s.values()) >= 0

        now = datetime(2026, 12, 25, tzinfo=UTC)
        vrow = {
            "cve": "CVE-2026-9999",
            "article_id": "v1",
            "title": "CVE-2026-9999 解説",
            "url": "https://x.example/v1",
            "ts": (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
            "category": "vulnerability",
            "kind": "vuln",
            "severity": "S2",
            "basis": "vuln",
            "jp": "none",
        }
        assert len(build_evidences([vrow], {}, scopes={"v1": "none"}, scope_mode="shadow")) == 1
        assert len(build_evidences([vrow], {}, scopes={"v1": "none"}, scope_mode="1")) == 0
        assert ArticleScope.NONE.value == "none"
