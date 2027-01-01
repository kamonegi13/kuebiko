"""A9-2 (LEDGER_IDENTIFIER_CHECK) 一次テキスト接地・状態遷移・修復単体テスト (Commit 2)。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from scripts.repair_ledger_fabricated_id import (
    BAD_ID,
    CORRECTION_DELTA_NOTE,
    GOOD_ID,
    apply_repair,
    restore_from_json,
    run_dry_run,
)
from src.assessment.ledger_id_check import evaluate_open_identifiers, evaluate_update_identifiers
from src.assessment.situation_store import RevisionRow, SituationStore
from src.content_gates.generation_checks import evaluate_ledger_identifiers
from src.storage.db_backend import connect
from src.storage.raw_grounding import RAW_GROUNDING_MIN_BODY_CHARS, RawGroundingText
from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository
from src.synthesis.grounded.estimate import Confidence, EvidenceItem, HypothesisScore, KeyJudgment

_LONG_EN = (
    "Security researchers analyzed a remote code execution campaign targeting enterprise servers "
    "across multiple regions and published detailed technical indicators for defenders."
)
_LONG_JA = (
    "セキュリティ研究者は企業向けサーバを標的とする遠隔コード実行の攻撃キャンペーンを分析し、"
    "防御側向けに詳細な技術的指標と緩和策を公表した。"
)


def _raw(aid: str, *, title: str = "", body: str = "") -> RawGroundingText:
    return RawGroundingText(
        article_id=aid,
        raw_titles=(title,) if title else (),
        raw_bodies=(body,) if body else (),
    )


def _judgment(claim: str, ev_ids: list[str], *, conf: Confidence = "high") -> KeyJudgment:
    return KeyJudgment(
        id="s-1",
        claim=claim,
        domain="cyber_incident",
        leading_hypothesis="H1",
        confidence=conf,
        confidence_basis="test",
        hypotheses=(
            HypothesisScore(hypothesis="H1", consistent=1, inconsistent=0, verdict="leading"),
        ),
        evidence=tuple(
            EvidenceItem(
                article_id=aid,
                polarity="supports",
                attribution_basis="vendor_confirmed",
                excerpt="excerpt",
                source_tier="vendor",
            )
            for aid in ev_ids
        ),
        key_assumptions=(),
        missing_evidence=(),
        indicators=(),
        claim_type="ongoing_activity",
        implication="",
    )


def _rev(claim: str, *, rev: int = 1, conf: str = "moderate") -> RevisionRow:
    return RevisionRow(
        situation_id="s-1",
        rev=rev,
        claim=claim,
        claim_type="ongoing_activity",
        leading_hypothesis="H0",
        confidence=conf,
        confidence_basis="prev",
        hypotheses_json="[]",
        assumptions_json="[]",
        missing_json="[]",
        indicators_json="[]",
        implication="",
        delta_type="opened",
        delta_note="",
        created_at="2026-12-28T00:00:00+00:00",
        run_id="",
    )


def _new_run(repo: RunHistoryRepository) -> int:
    return repo.start_run(
        RunRecord(started_at=datetime(2026, 12, 28, tzinfo=UTC), pipeline="test", dry_run=True)
    )


def _seed_article(
    repo: RunHistoryRepository,
    *,
    run_id: int,
    article_id: str,
    title: str,
    original_title: str | None,
    summary: str,
    body: str,
    body_ja: str | None = None,
) -> None:
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            url=f"https://example.test/{article_id}",
            title=title,
            original_title=original_title,
            feed_title="TestFeed",
            feed_url="https://example.test/feed",
            summary=summary,
            status="posted",
        )
    )
    if body:
        repo.update_article_body(article_id, body)
    if body_ja:
        repo.update_article_body_ja(article_id, body_ja)


class TestRawGroundingRepo:
    """R2 必須テスト + 自己接地禁止 (body_ja / summary 非参照) + 複数行統合。"""

    def test_r2_excludes_chinese_and_single_kanji_english_title_fallback(
        self, tmp_path: Path
    ) -> None:
        repo = RunHistoryRepository(tmp_path / "t.db")
        run_id = _new_run(repo)
        # 1) 中国語本文 + original_title 空: LLM 翻訳済み title 内の CVE に自己接地してはならない
        _seed_article(
            repo,
            run_id=run_id,
            article_id="cn-1",
            title="CVE-2099-9999 の翻訳タイトル",
            original_title=None,
            summary="CVE-2099-9999 要約",
            body="研究人員於本月揭露遠端執行漏洞，影響多款伺服器產品並造成企業內部環境受影響。" * 3,
            body_ja="CVE-2099-9999 を含む翻訳本文" * 5,
        )
        # 2) 漢字 1 語混入の英語本文 + original_title 空: title に fallback してはならない
        _seed_article(
            repo,
            run_id=run_id,
            article_id="en-kanji-1",
            title="CVE-2099-8888 の翻訳タイトル",
            original_title="",
            summary="CVE-2099-8888 要約",
            body=f"{_LONG_EN} Threat group nicknamed 龍 targeted telecom routers.",
            body_ja="CVE-2099-8888 を含む翻訳本文" * 5,
        )
        # 3) 日本語かな本文 + original_title 空: 一次日本語記事なので title を補う
        _seed_article(
            repo,
            run_id=run_id,
            article_id="ja-1",
            title="CVE-2099-7777 の一次日本語見出し",
            original_title=None,
            summary="CVE-2099-6666 要約のみ",
            body=_LONG_JA,
        )
        got = repo.get_article_raw_grounding_texts(["cn-1", "en-kanji-1", "ja-1"])
        assert "CVE-2099-9999" not in got["cn-1"].combined()
        assert "CVE-2099-8888" not in got["en-kanji-1"].combined()
        assert "CVE-2099-7777" in got["ja-1"].combined()
        assert "CVE-2099-6666" not in got["ja-1"].combined()

    def test_short_paywall_body_marks_has_body_false(self) -> None:
        short = _raw("a-1", title="Headline", body="A" * (RAW_GROUNDING_MIN_BODY_CHARS - 1))
        assert not short.has_body
        full = _raw("a-2", title="Headline", body="A" * RAW_GROUNDING_MIN_BODY_CHARS)
        assert full.has_body


class TestEvaluateLedgerIdentifiers:
    """M6 / M9 3 層照合・near-miss 1 桁誤り・unverifiable 非隠蔽テスト。"""

    def test_digit_perturbed_cve_detected_with_near_miss(self) -> None:
        raw_texts = {
            "a1": _raw("a1", title="Advisory", body=f"{_LONG_EN} CVE-2099-0708 exploited.")
        }
        res = evaluate_ledger_identifiers(
            "攻撃者が CVE-2099-0748 を悪用している。",
            cited_ids=["a1"],
            strong_hist_ids=[],
            weak_hist_ids=[],
            raw_texts=raw_texts,
        )
        assert res.status == "unsupported"
        assert res.unresolved_ids == ("CVE-2099-0748",)
        assert res.near_miss_pairs == (("CVE-2099-0748", "CVE-2099-0708"),)
        assert len(res.hits) == 1

    def test_three_layer_strong_vs_weak_separation(self) -> None:
        raw_texts = {
            "cited": _raw("cited", body=_LONG_EN),
            "strong": _raw("strong", body=f"{_LONG_EN} CVE-2099-1111"),
            "weak": _raw("weak", body=f"{_LONG_EN} CVE-2099-2222"),
        }
        r_strong = evaluate_ledger_identifiers(
            "CVE-2099-1111 の悪用が継続。",
            cited_ids=["cited"],
            strong_hist_ids=["strong"],
            weak_hist_ids=["weak"],
            raw_texts=raw_texts,
        )
        assert r_strong.status == "supported"

        r_weak = evaluate_ledger_identifiers(
            "CVE-2099-2222 の悪用が継続。",
            cited_ids=["cited"],
            strong_hist_ids=["strong"],
            weak_hist_ids=["weak"],
            raw_texts=raw_texts,
        )
        assert r_weak.status == "supported_via_weak"

    def test_missing_cited_vs_missing_history_retains_unresolved_ids(self) -> None:
        raw_texts = {
            "cited_full": _raw("cited_full", body=f"{_LONG_EN} CVE-2099-0708"),
            "cited_empty": _raw("cited_empty", title="No body", body=""),
            "hist_empty": _raw("hist_empty", title="No body", body=""),
        }
        r_unv = evaluate_ledger_identifiers(
            "CVE-2099-0748 を悪用。",
            cited_ids=["cited_full", "cited_empty"],
            strong_hist_ids=[],
            weak_hist_ids=[],
            raw_texts=raw_texts,
        )
        assert r_unv.status == "unverifiable"
        assert r_unv.unresolved_ids == ("CVE-2099-0748",)
        assert r_unv.near_miss_pairs == (("CVE-2099-0748", "CVE-2099-0708"),)
        assert r_unv.hits == ()

        r_cited = evaluate_ledger_identifiers(
            "CVE-2099-0748 を悪用。",
            cited_ids=["cited_full"],
            strong_hist_ids=["hist_empty"],
            weak_hist_ids=[],
            raw_texts=raw_texts,
        )
        assert r_cited.status == "unsupported_cited"
        assert r_cited.unresolved_ids == ("CVE-2099-0748",)
        assert len(r_cited.hits) == 1


class TestStateTransitionTableR4:
    """M7 / R4 完全状態遷移表の網羅テスト。"""

    def _setup(self, tmp_path: Path) -> tuple[RunHistoryRepository, SituationStore]:
        db_path = tmp_path / "r4.db"
        repo = RunHistoryRepository(db_path)
        store = SituationStore(db_path)
        run_id = _new_run(repo)
        for aid, body in (
            ("a-good", f"{_LONG_EN} CVE-2099-0708 confirmed."),
            ("a-weak", f"{_LONG_EN} CVE-2099-5555 mentioned."),
            ("a-empty", ""),
        ):
            _seed_article(
                repo,
                run_id=run_id,
                article_id=aid,
                title=aid,
                original_title=aid,
                summary="",
                body=body,
            )
        return repo, store

    def test_updated_mode1_reverts_when_prev_supported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("LEDGER_IDENTIFIER_CHECK", "1")
        repo, store = self._setup(tmp_path)
        out = evaluate_update_identifiers(
            sid="s-1",
            j=_judgment("CVE-2099-0748 を悪用", ["a-good"], conf="high"),
            prev=_rev("CVE-2099-0708 を悪用", conf="moderate"),
            candidate_title="CVE-2099-0748 を悪用",
            repo=repo,
            store=store,
        )
        assert not out.hold_write
        assert out.force_no_change
        assert out.suppress_title_update
        assert out.judgment.claim == "CVE-2099-0708 を悪用"
        assert out.judgment.confidence == "moderate"
        assert out.judgment.leading_hypothesis == "H0"

    @pytest.mark.parametrize(
        "prev_claim,hist_setup,expect_hold",
        [
            ("CVE-2099-5555 を悪用", "weak", True),  # prev=supported_via_weak (R4)
            ("CVE-2099-0748 を悪用", "none", True),  # prev=unsupported (M7)
            ("CVE-2099-8888 を悪用", "hist_empty", False),  # new=unsupported_cited -> observe only
        ],
    )
    def test_updated_mode1_holds_revision_when_prev_not_cleanly_supported(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        prev_claim: str,
        hist_setup: str,
        expect_hold: bool,
    ) -> None:
        monkeypatch.setenv("LEDGER_IDENTIFIER_CHECK", "1")
        repo, store = self._setup(tmp_path)
        row = store.open_situation(
            title="t",
            domain="cyber_incident",
            anchors=frozenset(),
            pir_ids=(),
            now_iso="2026-12-28T00:00:00Z",
        )
        if hist_setup == "weak":
            store.record_assessment(
                situation_id=row.situation_id,
                article_id="a-weak",
                assessed_at="2026-12-28T00:00:00Z",
                polarity="supports",
                attribution_basis="technical",
                excerpt="",
                source_tier="vendor",
                assigned_by="token",
            )
        elif hist_setup == "hist_empty":
            store.record_assessment(
                situation_id=row.situation_id,
                article_id="a-empty",
                assessed_at="2026-12-28T00:00:00Z",
                polarity="supports",
                attribution_basis="technical",
                excerpt="",
                source_tier="vendor",
                assigned_by="anchor",
            )
        out = evaluate_update_identifiers(
            sid=row.situation_id,
            j=_judgment("CVE-2099-0748 を悪用", ["a-good"]),
            prev=_rev(prev_claim),
            candidate_title="CVE-2099-0748 を悪用",
            repo=repo,
            store=store,
        )
        assert out.hold_write is expect_hold

    def test_opened_mode1_transitions(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("LEDGER_IDENTIFIER_CHECK", "1")
        repo, _ = self._setup(tmp_path)
        out_ok = evaluate_open_identifiers(
            j=_judgment("CVE-2099-0708 の悪用", ["a-good"]), repo=repo, ref_id="c1"
        )
        assert not out_ok.hold_write
        out_unv = evaluate_open_identifiers(
            j=_judgment("CVE-2099-0748 の悪用", ["a-empty"]), repo=repo, ref_id="c2"
        )
        assert not out_unv.hold_write
        out_bad = evaluate_open_identifiers(
            j=_judgment("CVE-2099-0748 の悪用", ["a-good"]), repo=repo, ref_id="c3"
        )
        assert out_bad.hold_write


class TestLedgerRepairScriptS4:
    """s-0d1d43d0227c 修復スクリプトの rev=9 前提・rev=10 追記・rev>=11 中止テスト (S4)。"""

    def _seed(self, db_path: Path) -> tuple[RunHistoryRepository, Any]:
        repo = RunHistoryRepository(db_path)
        store = SituationStore(db_path)
        run_id = _new_run(repo)
        _seed_article(
            repo,
            run_id=run_id,
            article_id="art-1",
            title="Advisory",
            original_title="Advisory",
            summary="",
            body=f"{_LONG_EN} Targets {GOOD_ID} for lateral movement.",
        )
        conn = connect(db_path)
        conn.row_factory = None
        import sqlite3

        if isinstance(conn, sqlite3.Connection):
            conn.row_factory = sqlite3.Row
        conn.execute(
            "INSERT INTO situations (situation_id, title, domain, kind, status, anchors,"
            " pir_ids, opened_at, last_evidence_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (
                "s-test",
                f"Threat group exploits {BAD_ID} on domain controllers.",
                "cyber_incident",
                "event",
                "active",
                "[]",
                "[]",
                "2026-11-01T00:00:00Z",
                "2026-12-30T00:00:00Z",
            ),
        )
        conn.execute(
            "INSERT INTO situation_revisions (situation_id, rev, run_id, claim, claim_type,"
            " leading_hypothesis, confidence, confidence_basis, hypotheses, assumptions,"
            " missing, indicators, implication, delta_type, delta_note, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "s-test",
                9,
                "",
                f"Threat group exploits {BAD_ID} on domain controllers.",
                "ongoing_activity",
                "H1",
                "moderate",
                "basis",
                "[]",
                "[]",
                "[]",
                "[]",
                "",
                "claim_revised",
                "old",
                "2026-12-30T00:00:00Z",
            ),
        )
        store.record_assessment(
            situation_id="s-test",
            article_id="art-1",
            assessed_at="2026-12-30T00:00:00Z",
            polarity="supports",
            attribution_basis="technical",
            excerpt="",
            source_tier="vendor",
            assigned_by="seed",
        )
        conn.commit()
        return repo, conn

    def test_apply_and_restore_and_abort_on_rev11(self, tmp_path: Path) -> None:
        db_path = tmp_path / "ledger.db"
        repo, conn = self._seed(db_path)
        backup = tmp_path / "b.json"

        assert run_dry_run(conn, repo, situation_id="s-test") is True
        new_rev = apply_repair(conn, repo, backup_path=backup, situation_id="s-test")
        assert new_rev == 10
        assert BAD_ID not in CORRECTION_DELTA_NOTE
        assert json.loads(backup.read_text(encoding="utf-8"))["bad_id_archived"] == BAD_ID

        conn.execute(
            "INSERT INTO situation_revisions (situation_id, rev, run_id, claim, claim_type,"
            " leading_hypothesis, confidence, confidence_basis, hypotheses, assumptions,"
            " missing, indicators, implication, delta_type, delta_note, created_at)"
            " SELECT situation_id, 11, run_id, claim, claim_type, leading_hypothesis, confidence,"
            " confidence_basis, hypotheses, assumptions, missing, indicators, implication,"
            " delta_type, delta_note, created_at"
            " FROM situation_revisions WHERE situation_id='s-test' AND rev=10"
        )
        conn.commit()
        with pytest.raises(RuntimeError, match="Restore aborted"):
            restore_from_json(conn, backup)

        conn.execute("DELETE FROM situation_revisions WHERE situation_id='s-test' AND rev=11")
        conn.commit()
        restore_from_json(conn, backup)
        row = conn.execute("SELECT title FROM situations WHERE situation_id='s-test'").fetchone()
        assert BAD_ID in row["title"]
        max_rev = conn.execute(
            "SELECT MAX(rev) FROM situation_revisions WHERE situation_id='s-test'"
        ).fetchone()[0]
        assert max_rev == 9
        conn.close()
