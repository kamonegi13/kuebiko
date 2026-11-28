"""台帳 claim の表示の縮小 (2026-11-20、11-19 監査 D1 P0-2b)。

改訂のたびに新しい被害組織を書き足して claim が伸び続け (最大 4,742 字)、状況総括の SIR 節を
6,000 字の途中で切らせていた。

- 表示 (``SLOT_CLAIM_DISPLAY_FIRST_SENTENCE`` = 0 / 1): ``DISPLAY_LONG_CHARS`` 字を超える claim は
  第 1 文 (… 付き) で描く。台帳の値は変えない。
- 書き込みの関門 (``LEDGER_CLAIM_LENGTH_GATE``) は **2026-11-28 に撤去**。改訂を捨てて前回を保つと
  新事実を失う (11-27 の当て直しで失わないのは 18/40 の不合格)。節の超過は
  ``SYNTHESIS_LENGTH_GATE`` と本表示の縮小で解決済み。
"""

from __future__ import annotations

import os

from src.synthesis.grounded.slot_render_extras import first_sentence

DISPLAY_LONG_CHARS = 200


def display_claim(claim: str) -> str:
    """長い claim を第 1 文で描く (旗 ``SLOT_CLAIM_DISPLAY_FIRST_SENTENCE``、既定 0)。"""
    if os.environ.get("SLOT_CLAIM_DISPLAY_FIRST_SENTENCE", "0").strip() != "1":
        return claim
    if len(claim) <= DISPLAY_LONG_CHARS:
        return claim
    return first_sentence(claim)


__all__ = ["display_claim"]
