"""AN-13 G2・G3・G5〜G8 の内容関門検査器テスト。"""

from __future__ import annotations

from src.content_gates.generation_checks import focus_number_hits, recap_identifier_hits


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
