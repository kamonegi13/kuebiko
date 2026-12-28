"""AN-13 G2・G3・G5〜G8 の内容関門検査器テスト。"""

from __future__ import annotations

from src.content_gates.generation_checks import recap_identifier_hits


def test_recap_identifier_hits_detects_fabricated_cve() -> None:
    """G2: 元記事に無い CVE を含む要点に当たりを返し、含まれる CVE は通す。"""
    hits = recap_identifier_hits("CVE-2026-99999 が悪用された。", "CVE-2026-11111 の報告。")
    assert len(hits) == 1
    assert hits[0].rule == "unsupported_identifier"
    assert recap_identifier_hits("CVE-2026-11111 が悪用された。", "CVE-2026-11111 の報告。") == []
