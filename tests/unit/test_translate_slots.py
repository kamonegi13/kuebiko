"""識別子・数量スパン検出 (src/cti/translate_slots.py / translate_quantity.py) の単体テスト。

識別子の例は架空の値。
"""

from __future__ import annotations

import pytest

from src.cti.translate_quantity import find_quantity_spans, to_japanese_quantity
from src.cti.translate_slots import (
    apply_slots,
    find_identifier_spans,
    restore_slots,
)

PROSE = "The attackers abused a misconfigured gateway to deploy a loader across the network. "


def _values(text: str) -> list[str]:
    return [s.original for s in find_identifier_spans(text)]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Fixed in CVE-2026-123639 today", ["CVE-2026-123639"]),
        ("Upgrade to version 1.31.9 now", ["1.31.9"]),
        ("build 7.2-64570-4 is affected", ["7.2-64570-4"]),
        ("the otherWellKnownObjects attribute", ["otherWellKnownObjects"]),
        ("requests to /cgi-bin/admin.cgi were seen", ["/cgi-bin/admin.cgi"]),
        ("scanner at 198.51.100.7:8080 hit", ["198.51.100.7:8080"]),
        ("patch KB5012345 and technique T1059.001 applied", ["KB5012345", "T1059.001"]),
    ],
)
def test_identifier_detection(text: str, expected: list[str]) -> None:
    assert _values(text) == expected


def test_plain_prose_has_no_identifier_slots() -> None:
    assert _values("Security researchers said that the Microsoft patch was late.") == []


def test_japanese_sentence_identifier_is_found() -> None:
    assert _values("影響を受けるのはバージョン2.10.4以前です。CVE-2026-100001 を参照") == [
        "2.10.4",
        "CVE-2026-100001",
    ]


def test_apply_and_restore_roundtrip_with_repeated_identifier() -> None:
    src = f"{PROSE}CVE-2026-123639 and CVE-2026-123639 again, plus 1.31.9."
    slotted = apply_slots(src, identifiers=True, quantities=False)
    assert "CVE-2026" not in slotted.text and "⟦I1⟧" in slotted.text and "⟦I3⟧" in slotted.text
    out = restore_slots(slotted, "攻撃者 ⟦I1⟧ と ⟦I2⟧ そして ⟦I3⟧ です。")
    assert out.text == "攻撃者 CVE-2026-123639 と CVE-2026-123639 そして 1.31.9 です。"
    assert out.lost_identifiers == 0


def test_dropped_slot_is_appended_to_its_paragraph() -> None:
    src = f"{PROSE}\n\nSee CVE-2026-100001 for details."
    slotted = apply_slots(src, identifiers=True, quantities=False)
    out = restore_slots(slotted, "訳1\n\n詳細を参照")
    assert out.lost_identifiers == 1
    assert out.text.split("\n\n")[1].endswith("CVE-2026-100001")


def test_mangled_and_duplicated_tokens_are_normalized() -> None:
    slotted = apply_slots("A CVE-2026-100001 B 1.31.9 C", identifiers=True, quantities=False)
    out = restore_slots(slotted, "A [I1] B ⟦I2⟧ ⟦I2⟧ C【Ｉ９】")
    assert out.text.count("1.31.9") == 1 and "CVE-2026-100001" in out.text
    assert "【Ｉ９】" in out.text


def test_split_slot_is_treated_as_dropped() -> None:
    slotted = apply_slots("Fix 1.31.9 now.", identifiers=True, quantities=False)
    out = restore_slots(slotted, "今すぐ ⟦I 1⟧ 修正")
    assert "1.31.9" in out.text


def test_existing_k_and_u_tokens_are_untouched_and_numbering_is_independent() -> None:
    src = "⟦K1⟧\nSee ⟦U1⟧ about CVE-2026-100001 and $27.66M."
    slotted = apply_slots(src, identifiers=True, quantities=True)
    assert "⟦K1⟧" in slotted.text and "⟦U1⟧" in slotted.text
    assert "⟦I1⟧" in slotted.text and "⟦Q1⟧" in slotted.text


@pytest.mark.parametrize(
    "num, scale, cur, expected",
    [
        ("100", "billion", "", "1,000億"),
        ("3.5", "million", "", "350万"),
        ("27.66", "M", "$", "2,766万ドル"),
        ("1.25", "bn", "€", "12.5億ユーロ"),
        ("5", "thousand", "", "5,000"),
        ("2", "trillion", "", "2兆"),
    ],
)
def test_quantity_conversion(num: str, scale: str, cur: str, expected: str) -> None:
    assert to_japanese_quantity(num, scale, cur) == expected


def test_quantity_spans_keep_unit_words_outside() -> None:
    spans = find_quantity_spans("It lost 100 billion euros and 4K video.")
    assert [(s.original, s.restored) for s in spans] == [("100 billion", "1,000億")]


def test_quantity_and_identifier_flags_are_independent() -> None:
    src = "Loss of $27.66M tied to CVE-2026-100001."
    only_q = apply_slots(src, identifiers=False, quantities=True)
    only_i = apply_slots(src, identifiers=True, quantities=False)
    assert "CVE-2026-100001" in only_q.text and "⟦Q1⟧" in only_q.text
    assert "$27.66M" in only_i.text and "⟦I1⟧" in only_i.text
