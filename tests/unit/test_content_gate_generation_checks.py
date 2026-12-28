"""AN-13 G2・G3・G5〜G8 の内容関門検査器テスト。"""

from __future__ import annotations

from src.content_gates.generation_checks import (
    focus_number_hits,
    focus_repetition_hits,
    ledger_identifier_hits,
    recap_identifier_hits,
    spotlight_number_hits,
    synthesis_identifier_hits,
)


def test_recap_identifier_hits_detects_fabricated_cve() -> None:
    """G2: 元記事に無い CVE を含む要点に当たりを返し、含まれる CVE は通す。"""
    hits = recap_identifier_hits("CVE-2026-99999 が悪用された。", "CVE-2026-11111 の報告。")
    assert len(hits) == 1
    assert hits[0].rule == "unsupported_identifier"
    assert recap_identifier_hits("CVE-2026-11111 が悪用された。", "CVE-2026-11111 の報告。") == []


def test_focus_number_hits_detects_digit_mismatch() -> None:
    """G3: プロンプトと桁が異なる数値に当たりを返す。"""
    hits = focus_number_hits("被害件数は 150 件と報告された。", "被害件数は 1500 件に上る。")
    assert len(hits) == 1
    assert hits[0].rule == "suspicious_number"
    assert focus_number_hits("被害件数は 150 件と報告された。", "被害件数は 150 件である。") == []


def test_focus_repetition_hits_detects_repeated_sentence() -> None:
    """G5: 同一文の反復を検知し切り詰め案を after に入れる。"""
    rep = "これはテストの長い繰り返し文であり監視が必要です。" * 4
    hits = focus_repetition_hits(rep)
    assert len(hits) == 1
    assert hits[0].after is not None
    assert len(hits[0].after) < len(rep)
    assert focus_repetition_hits("通常の簡潔な要点です。") == []


def test_spotlight_number_hits_detects_digit_mismatch() -> None:
    """G6: Spotlight 出力とプロンプトで桁が異なる数値に当たりを返す。"""
    hits = spotlight_number_hits("影響を受けた組織は 250 社。", "影響を受けた組織は 2500 社。")
    assert len(hits) == 1
    assert hits[0].rule == "suspicious_number"
    assert spotlight_number_hits("影響を受けた組織は 250 社。", "影響は 250 社に及ぶ。") == []


def test_ledger_identifier_hits_detects_ungrounded_cve() -> None:
    """G7: 証拠に無い CVE を含む台帳結論文に当たりを返す。"""
    hits = ledger_identifier_hits("CVE-2026-88888 の悪用が拡大。", "CVE-2026-12345 に関する報道。")
    assert len(hits) == 1
    assert hits[0].field_name == "claim"
    assert ledger_identifier_hits("CVE-2026-12345 の悪用が拡大。", "CVE-2026-12345 の報道。") == []


def test_synthesis_identifier_hits_detects_ungrounded_cve() -> None:
    """G8: source_corpus に無い CVE を含む状況総括に当たりを返す。"""
    hits = synthesis_identifier_hits(
        "CVE-2026-77777 が主要事案となった。",
        "CVE-2026-11111 の侵入事例。",
        field_name="overall",
    )
    assert len(hits) == 1
    assert hits[0].field_name == "overall"
    assert (
        synthesis_identifier_hits("CVE-2026-11111 が主要事案。", "CVE-2026-11111 の侵入事例。")
        == []
    )
