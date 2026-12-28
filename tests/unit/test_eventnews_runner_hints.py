"""EVENTNEWS_COVERAGE_REWRITE 旗の挙動テスト (IN-05 手順1)。"""

from __future__ import annotations

import pytest

from src.eventnews import runner
from src.eventnews.models import EventNewsDraft, FactItem, GateResult
from src.tools.identifier_catalog import build_catalog


def _gate_with_fact(text: str) -> GateResult:
    draft = EventNewsDraft(
        headline="脆弱性対応",
        bluf="重大な脆弱性が確認された。",
        key_points=[],
        facts=[FactItem(text=text, source_index=1, paragraph=1, section="what")],
        discrepancies=[],
        caveats=[],
        unknowns=[],
    )
    return GateResult(
        draft=draft, verified=True, dropped_lines=0, repaired_ids=0, substituted_ids=0
    )


def test_missing_identifier_does_not_trigger_rewrite_when_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EVENTNEWS_COVERAGE_REWRITE=0 では識別子の抜けだけでは書き直しヒントを出さない。"""
    monkeypatch.setenv("EVENTNEWS_COVERAGE_REWRITE", "0")
    gate = _gate_with_fact("対象製品で修正版が公開された。")
    catalog = build_catalog(["CVE-2026-99999 affects product X."], version_v2=True)
    bodies = {1: "Vendor released a patch for CVE-2026-99999 today."}
    texts = {1: "Vendor released a patch for CVE-2026-99999 today."}

    hints = runner._rewrite_hints(gate, bodies, texts, "ev-1", catalog)
    assert hints == []


def test_missing_identifier_triggers_rewrite_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """既定 (1) では従来どおり識別子の抜けが書き直しヒントに入る。"""
    monkeypatch.delenv("EVENTNEWS_COVERAGE_REWRITE", raising=False)
    gate = _gate_with_fact("対象製品で修正版が公開された。")
    catalog = build_catalog(["CVE-2026-99999 affects product X."], version_v2=True)
    bodies = {1: "Vendor released a patch for CVE-2026-99999 today."}
    texts = {1: "Vendor released a patch for CVE-2026-99999 today."}

    hints = runner._rewrite_hints(gate, bodies, texts, "ev-1", catalog)
    assert len(hints) == 1
    assert "CVE-2026-99999" in hints[0]


def test_verbatim_still_triggers_rewrite(monkeypatch: pytest.MonkeyPatch) -> None:
    """EVENTNEWS_COVERAGE_REWRITE=0 でも原文の丸写しは引き続き書き直し対象になる。"""
    monkeypatch.setenv("EVENTNEWS_COVERAGE_REWRITE", "0")
    copied = "セキュリティ企業は複数の金融機関を狙う新たなランサムウェア攻撃を確認したと発表した。"
    gate = _gate_with_fact(copied)
    catalog = build_catalog(["CVE-2026-99999 " + copied], version_v2=True)
    bodies = {1: copied}
    texts = {1: copied}

    hints = runner._rewrite_hints(gate, bodies, texts, "ev-1", catalog)
    assert any("原文の表現" in h for h in hints)
