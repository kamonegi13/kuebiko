"""WF-2-09b: ACH implication sentence-boundary cut unit tests (P1-18 常時有効化)."""

from __future__ import annotations

from src.synthesis.grounded.passes import _trim_implication


def test_implication_cuts_at_sentence_boundary() -> None:
    s1 = "重要な影響が国内金融機関に波及している。" * 18  # 360 chars
    s2 = "これは途中で途切れる予定の長い文であり句点がまだ来ない" * 4
    out = _trim_implication(s1 + s2)
    assert out == s1
    assert out.endswith("。")
    assert len(out) <= 400


def test_implication_no_period_falls_back_to_400_chars() -> None:
    no_period = "句点が存在しない長い文字列" * 40
    out = _trim_implication(no_period)
    assert len(out) == 400
    assert out == no_period[:400]
