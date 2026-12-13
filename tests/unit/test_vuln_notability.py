"""注目すべき脆弱性 (vuln_notability) の純ロジックの unit test。

事前登録: docs/replay_prereg/vuln_notability_1213.md。DB・KEV cache に依存しない。
NemesIIS 型は回帰テストとして置くが、合格の根拠にはしない (事前登録 §5)。
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from src.cti.vuln_notability import (
    CveEvidence,
    SubjectArticle,
    bundle_by_event,
    classify,
    is_subject,
    rank,
)

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)


def _art(
    aid: str = "a1",
    *,
    days_ago: float = 1.0,
    basis: str = "no_axes",
    severity: str | None = None,
    jp: str = "none",
    title: str = "t",
) -> SubjectArticle:
    return SubjectArticle(
        article_id=aid,
        title=title,
        url=f"https://example.invalid/{aid}",
        ts=NOW - timedelta(days=days_ago),
        severity=severity,
        basis=basis,
        jp=jp,
    )


def _ev(cve: str, *arts: SubjectArticle, kev: date | None = None) -> CveEvidence:
    return CveEvidence(cve=cve, kev_added=kev, articles=tuple(arts))


# ---------- is_subject ----------


def test_is_subject_true_when_cve_in_title() -> None:
    assert is_subject("CVE-2026-1", "IIS の CVE-2026-1 が悪用", n_cves=5, is_roundup=False)


def test_is_subject_true_when_only_cve_of_article() -> None:
    assert is_subject("CVE-2026-1", "IIS の脆弱性", n_cves=1, is_roundup=False)


def test_is_subject_false_when_one_of_many_cves_not_in_title() -> None:
    assert not is_subject("CVE-2026-1", "Patch Tuesday まとめ", n_cves=40, is_roundup=False)


def test_is_subject_false_for_roundup_even_if_in_title() -> None:
    assert not is_subject("CVE-2026-1", "今月の CVE-2026-1 動向", n_cves=1, is_roundup=True)


# ---------- classify: 階層 ----------


def test_fresh_kev_with_subject_article_is_t1() -> None:
    ev = _ev("CVE-2026-1", _art(days_ago=1), kev=NOW.date() - timedelta(days=3))
    v = classify(ev, NOW)
    assert v is not None and v.tier == "T1"
    assert any("KEV" in r for r in v.reasons)


def test_japan_exploited_is_t0_even_when_old_state() -> None:
    ev = _ev(
        "CVE-2026-2",
        _art(days_ago=2, basis="exploited", jp="affected"),
        _art("a0", days_ago=40, basis="exploited"),
    )
    v = classify(ev, NOW)
    assert v is not None and v.tier == "T0"


def test_exploited_but_not_new_is_t2() -> None:
    ev = _ev(
        "CVE-2026-3",
        _art(days_ago=2, basis="exploited_product"),
        _art("a0", days_ago=30, basis="exploited"),
    )
    v = classify(ev, NOW)
    assert v is not None and v.tier == "T2"


def test_first_exploited_article_within_7_days_is_t1_without_kev() -> None:
    ev = _ev("CVE-2026-4", _art(days_ago=2, basis="exploited"))
    v = classify(ev, NOW)
    assert v is not None and v.tier == "T1"


def test_poc_or_critical_without_exploitation_is_t3() -> None:
    assert classify(_ev("CVE-2026-5", _art(basis="poc")), NOW).tier == "T3"  # type: ignore[union-attr]
    assert classify(_ev("CVE-2026-6", _art(basis="cvss_critical")), NOW).tier == "T3"  # type: ignore[union-attr]


def test_old_kev_outside_evidence_window_is_not_exploitation() -> None:
    # KEV 掲載から 90 日超の再報は悪用の根拠にしない (kev_client と同じ窓)。
    ev = _ev("CVE-2024-9", _art(days_ago=1, basis="derivative"), kev=date(2024, 11, 7))
    assert classify(ev, NOW) is None


def test_old_kev_with_fresh_exploited_axis_is_t2_not_t1() -> None:
    ev = _ev(
        "CVE-2025-9",
        _art("a1", days_ago=1, basis="exploited"),
        _art("a0", days_ago=20, basis="exploited"),
        kev=date(2025, 12, 17),
    )
    v = classify(ev, NOW)
    assert v is not None and v.tier == "T2"


def test_no_signal_returns_none() -> None:
    assert classify(_ev("CVE-2026-7", _art(basis="no_axes")), NOW) is None


def test_retention_14_days_after_last_subject_article() -> None:
    ev = _ev("CVE-2026-8", _art(days_ago=15, basis="exploited"))
    assert classify(ev, NOW) is None


def test_no_subject_articles_returns_none() -> None:
    assert classify(_ev("CVE-2026-9", kev=NOW.date()), NOW) is None


# ---------- rank ----------


def test_rank_orders_tiers_then_japan_then_severity_then_recency() -> None:
    t1_new = _ev("CVE-A", _art("a", days_ago=1, basis="exploited", severity="S3"))
    t0_jp = _ev(
        "CVE-B",
        _art("b", days_ago=5, basis="exploited", jp="targeted"),
        _art("b0", days_ago=30, basis="exploited"),
    )
    t3 = _ev("CVE-C", _art("c", days_ago=0.1, basis="cvss_critical", severity="S3"))
    t1_other = _ev("CVE-D", _art("d", days_ago=0.5, basis="exploited", severity="S2"))
    out = rank([t3, t1_other, t1_new, t0_jp], NOW)
    assert [v.cve for v in out] == ["CVE-B", "CVE-A", "CVE-D", "CVE-C"]


def test_article_volume_does_not_raise_rank() -> None:
    # 収集量を重要性の代理にしない (CLAUDE.md §7)。記事 50 本でも 1 本でも同じ順 → id 順。
    many = _ev("CVE-Z", *[_art(f"m{i}", days_ago=1, basis="exploited") for i in range(50)])
    one = _ev("CVE-Y", _art("o", days_ago=1, basis="exploited"))
    first = rank([many, one], NOW)
    second = rank([one, many], NOW)
    assert [v.cve for v in first] == [v.cve for v in second]


def test_rank_uses_cvss_only_as_final_tiebreak() -> None:
    a = _ev("CVE-A", _art("a", days_ago=1, basis="exploited"))
    b = _ev("CVE-B", _art("b", days_ago=1, basis="exploited"))
    out = rank([a, b], NOW, cvss={"CVE-A": 5.0, "CVE-B": 9.8})
    assert [v.cve for v in out] == ["CVE-B", "CVE-A"]


# ---------- bundle_by_event ----------


def test_cves_in_same_event_become_one_card() -> None:
    v1 = classify(_ev("CVE-1", _art("a", basis="exploited")), NOW)
    v2 = classify(_ev("CVE-2", _art("b", days_ago=2, basis="exploited")), NOW)
    v3 = classify(_ev("CVE-3", _art("c", days_ago=3, basis="poc")), NOW)
    assert v1 and v2 and v3
    cards = bundle_by_event(
        [v1, v2, v3],
        root_by_cve={"CVE-1": "ev-x", "CVE-2": "ev-x"},
        headline_by_root={"ev-x": "NemesIIS の悪用"},
    )
    assert len(cards) == 2
    assert cards[0].cves == ("CVE-1", "CVE-2")
    assert cards[0].headline == "NemesIIS の悪用"
    assert cards[1].cves == ("CVE-3",)


def test_card_tier_is_best_tier_of_members() -> None:
    v_t3 = classify(_ev("CVE-1", _art("a", basis="poc")), NOW)
    v_t0 = classify(_ev("CVE-2", _art("b", basis="exploited", jp="affected")), NOW)
    assert v_t3 and v_t0
    cards = bundle_by_event(
        [v_t3, v_t0], root_by_cve={"CVE-1": "ev-x", "CVE-2": "ev-x"}, headline_by_root={}
    )
    assert len(cards) == 1 and cards[0].tier == "T0"
    assert cards[0].headline is None


# ---------- 同じ事象の日本関連 (見出しに CVE が無い被害報告の記事) ----------


def test_japan_report_in_same_event_makes_t0_with_reason() -> None:
    ev = CveEvidence(
        cve="CVE-2026-1",
        kev_added=NOW.date() - timedelta(days=3),
        articles=(_art(days_ago=1),),
        context_jp="affected",
    )
    v = classify(ev, NOW)
    assert v is not None and v.tier == "T0" and v.jp == "affected"
    assert "日本で被害報告 (同一事象)" in v.reasons


def test_context_jp_does_not_create_notability_without_exploitation() -> None:
    ev = CveEvidence(
        cve="CVE-2026-1", kev_added=None, articles=(_art(basis="no_axes"),), context_jp="affected"
    )
    assert classify(ev, NOW) is None


# ---------- v2: 今の KEV 状態 / 並びは状態が変わった時刻 ----------


def test_kev_listing_today_counts_even_when_subject_article_predates_it() -> None:
    # 主題記事が KEV 掲載の 12 日前でも、今 KEV に載った (3 日前) 事実が悪用の根拠。
    ev = _ev(
        "CVE-2026-1",
        _art(days_ago=12, basis="cvss_critical"),
        kev=NOW.date() - timedelta(days=3),
    )
    v = classify(ev, NOW)
    assert v is not None and v.tier == "T1"
    assert any("KEV" in r for r in v.reasons)


def test_kev_older_than_evidence_window_is_not_current_exploitation() -> None:
    ev = _ev(
        "CVE-2026-1",
        _art(days_ago=1, basis="cvss_critical"),
        kev=NOW.date() - timedelta(days=120),
    )
    v = classify(ev, NOW)
    assert v is not None and v.tier == "T3"


def test_within_tier_order_follows_onset_not_latest_article() -> None:
    # A は状態が変わったのが古いが、さっき続報が出た。B は新しく状態が変わった。
    a = _ev(
        "CVE-A",
        _art("a2", days_ago=0.1, basis="exploited", severity="S3"),
        _art("a1", days_ago=5, basis="exploited", severity="S3"),
    )
    b = _ev("CVE-B", _art("b1", days_ago=1, basis="exploited", severity="S3"))
    assert [v.cve for v in rank([a, b], NOW)] == ["CVE-B", "CVE-A"]
