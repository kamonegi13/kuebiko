"""台帳 claim の表示の縮小 (2026-11-20、11-19 監査 D1 P0-2b)。

長い claim を表示で第 1 文にする。書き込みの関門 (LEDGER_CLAIM_LENGTH_GATE) は 11-28 に撤去。
"""

from __future__ import annotations

import pytest

from src.assessment.claim_length import display_claim
from src.tools.text_budget import cut_at_sentence

PRIOR = "X 社のメール配信サービスへの侵入で、複数の顧客企業から情報が流出した。"


def test_display_shortens_long_claim_to_first_sentence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLOT_CLAIM_DISPLAY_FIRST_SENTENCE", "1")
    long_claim = "最初の文である。" + "続く文が長く続く。" * 60
    shown = display_claim(long_claim)
    assert len(shown) < 200 and shown.startswith("最初の文である")


def test_display_keeps_short_claim(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLOT_CLAIM_DISPLAY_FIRST_SENTENCE", "1")
    assert display_claim(PRIOR) == PRIOR


def test_cut_at_sentence_never_cuts_mid_sentence() -> None:
    text = "一文目。二文目はとても長い文である。三文目。"
    assert cut_at_sentence(text, 12) == "一文目。"
