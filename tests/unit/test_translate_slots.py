"""翻訳の識別子・数量の枠 (src/cti/translate_slots.py + body_translator の配線)。

識別子の例は架空の値。
"""

from __future__ import annotations

import hashlib

import pytest

from src.cti.body_translator import BODY_TRANSLATE_SYSTEM_PROMPT, translate_body
from src.cti.translate_quantity import find_quantity_spans, to_japanese_quantity
from src.cti.translate_slot_verify import verify_restored
from src.cti.translate_slots import (
    apply_slots,
    find_identifier_spans,
    identifier_slots_mode,
    quantity_slots_mode,
    restore_slots,
)
from tests.unit.test_body_translator import FakeLLM

PROSE = "The attackers abused a misconfigured gateway to deploy a loader across the network. "
_PLAIN_PROMPT_SHA = hashlib.sha256(BODY_TRANSLATE_SYSTEM_PROMPT.encode()).hexdigest()


def _values(text: str) -> list[str]:
    return [s.original for s in find_identifier_spans(text)]


def test_modes_default_to_zero_and_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRANSLATE_IDENTIFIER_SLOTS", raising=False)
    monkeypatch.delenv("TRANSLATE_QUANTITY_SLOTS", raising=False)
    assert identifier_slots_mode() == "0" and quantity_slots_mode() == "0"
    monkeypatch.setenv("TRANSLATE_IDENTIFIER_SLOTS", "shadow")
    monkeypatch.setenv("TRANSLATE_QUANTITY_SLOTS", "1")
    assert identifier_slots_mode() == "shadow" and quantity_slots_mode() == "1"
    monkeypatch.setenv("TRANSLATE_IDENTIFIER_SLOTS", "bogus")
    assert identifier_slots_mode() == "0"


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
    assert "【Ｉ９】" in out.text  # 範囲外の番号は誤爆を避けて触らない


def test_split_slot_is_treated_as_dropped() -> None:
    slotted = apply_slots("Fix 1.31.9 now.", identifiers=True, quantities=False)
    out = restore_slots(slotted, "今すぐ ⟦I 1⟧ 修正")  # 空白入りの崩れ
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


def test_verify_restored_flags_garbled_identifier_and_quantity() -> None:
    src = "Fixed in CVE-2026-123639 (1.31.9); loss of 100 billion euros."
    good = "CVE-2026-123639 (1.31.9) で修正。1,000億ユーロの損失。"
    bad = "CVE-2026-123963 (31.9) で修正。100億ユーロの損失。"
    assert verify_restored(src, good) == []
    kinds = {v.kind for v in verify_restored(src, bad)}
    assert {"identifier_missing", "quantity_missing"} <= kinds
    assert [v.kind for v in verify_restored("x", "訳 ⟦I1⟧")] == ["slot_token_left"]


# --- body_translator の配線 ---


async def test_flags_zero_send_the_same_system_prompt_and_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TRANSLATE_IDENTIFIER_SLOTS", raising=False)
    monkeypatch.delenv("TRANSLATE_QUANTITY_SLOTS", raising=False)
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "0")
    llm = FakeLLM(["訳"])
    source = f"{PROSE}CVE-2026-123639 cost 100 billion euros."
    await translate_body(llm, source)
    system = llm.kwargs[0]["system"] or ""
    assert hashlib.sha256(system.encode()).hexdigest() == _PLAIN_PROMPT_SHA
    assert source in llm.prompts[0]


async def test_shadow_does_not_change_llm_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSLATE_IDENTIFIER_SLOTS", "shadow")
    monkeypatch.setenv("TRANSLATE_QUANTITY_SLOTS", "shadow")
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "0")
    llm = FakeLLM(["訳"])
    source = f"{PROSE}CVE-2026-123639 cost 100 billion euros."
    await translate_body(llm, source)
    assert source in llm.prompts[0] and "⟦" not in llm.prompts[0]
    assert "⟦" not in (llm.kwargs[0]["system"] or "")


async def test_identifier_slots_on_restores_original(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSLATE_IDENTIFIER_SLOTS", "1")
    monkeypatch.delenv("TRANSLATE_QUANTITY_SLOTS", raising=False)
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "0")
    llm = FakeLLM(["攻撃者は ⟦I1⟧ を悪用し、⟦I2⟧ で修正された。"])
    source = f"{PROSE}CVE-2026-123639 was fixed in 1.31.9."
    out = await translate_body(llm, source)
    assert "CVE-2026-123639" not in llm.prompts[0] and "⟦I1⟧" in llm.prompts[0]
    assert "⟦I" in (llm.kwargs[0]["system"] or "") and "⟦Q" not in (llm.kwargs[0]["system"] or "")
    assert out == "攻撃者は CVE-2026-123639 を悪用し、1.31.9 で修正された。"


async def test_quantity_slots_on_converts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRANSLATE_IDENTIFIER_SLOTS", raising=False)
    monkeypatch.setenv("TRANSLATE_QUANTITY_SLOTS", "1")
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "0")
    llm = FakeLLM(["損失は ⟦Q1⟧ ユーロに上った。"])
    out = await translate_body(llm, f"{PROSE}The loss reached 100 billion euros.")
    assert "100 billion" not in llm.prompts[0]
    assert "1,000億" in out


async def test_slots_coexist_with_passthrough_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSLATE_IDENTIFIER_SLOTS", "1")
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "1")
    url = "https://example.test/ioc/payload"
    llm = FakeLLM(["攻撃者は ⟦I1⟧ を悪用した。詳細は ⟦U1⟧ を参照。\n\n⟦K1⟧"])
    source = f"{PROSE}CVE-2026-123639 is covered at {url} for the readers.\n\n{url}.bin"
    out = await translate_body(llm, source)
    assert "CVE-2026-123639" in out and url in out
    assert "⟦" not in out


async def test_no_candidates_falls_back_to_plain_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSLATE_IDENTIFIER_SLOTS", "1")
    monkeypatch.setenv("TRANSLATE_QUANTITY_SLOTS", "1")
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "0")
    llm = FakeLLM(["訳"])
    await translate_body(llm, PROSE)
    system = llm.kwargs[0]["system"] or ""
    assert hashlib.sha256(system.encode()).hexdigest() == _PLAIN_PROMPT_SHA
