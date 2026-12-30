"""WF-2-09b: ACH_IMPLICATION_SENTENCE_CUT unit tests (including no-period fallback)."""

from __future__ import annotations

import pytest

from src.synthesis.grounded.passes import _trim_implication


def test_implication_flag_off_slices_at_400(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACH_IMPLICATION_SENTENCE_CUT", "0")
    s1 = "これは最初の分析文です。" * 15  # 180 chars
    s2 = "二番目の文で途中まで続く長い解説" * 15
    raw = s1 + s2
    out = _trim_implication(raw)
    assert len(out) == 400
    assert out == raw[:400]


def test_implication_flag_on_cuts_at_sentence_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACH_IMPLICATION_SENTENCE_CUT", "1")
    s1 = "重要な影響が国内金融機関に波及している。" * 18  # 360 chars
    s2 = "これは途中で途切れる予定の長い文であり句点がまだ来ない" * 4
    out = _trim_implication(s1 + s2)
    assert out == s1
    assert out.endswith("。")
    assert len(out) <= 400


def test_implication_flag_on_no_period_falls_back_to_400_chars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACH_IMPLICATION_SENTENCE_CUT", "1")
    no_period = "句点が存在しない長い文字列" * 40
    out = _trim_implication(no_period)
    assert len(out) == 400
    assert out == no_period[:400]
