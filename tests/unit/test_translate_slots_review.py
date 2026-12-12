"""翻訳の枠のレビュー指摘 (範囲の数量・版の誤検出・崩れ・例外・ログ) のテスト。"""

from __future__ import annotations

import pytest

from src.cti import body_translator
from src.cti.body_translator import translate_body
from src.cti.translate_quantity import find_quantity_spans
from src.cti.translate_slots import apply_slots, find_identifier_spans, restore_slots
from tests.unit.test_body_translator import FakeLLM

PROSE = "The attackers abused a misconfigured gateway to deploy a loader across the network. "
_URL = "https://example.test/ioc/payload"
_MIXED = f"{PROSE}CVE-2026-123639 cost 100 billion euros. See {_URL} for details.\n\n{_URL}.bin"


def _values(text: str) -> list[str]:
    return [s.original for s in find_identifier_spans(text)]


async def _prompts_for(
    monkeypatch: pytest.MonkeyPatch, ident: str | None, qty: str | None
) -> tuple[list[str], str]:
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "1")
    for env, value in (("TRANSLATE_IDENTIFIER_SLOTS", ident), ("TRANSLATE_QUANTITY_SLOTS", qty)):
        if value is None:
            monkeypatch.delenv(env, raising=False)
        else:
            monkeypatch.setenv(env, value)
    llm = FakeLLM(["訳 ⟦K1⟧ ⟦U1⟧"])
    await translate_body(llm, _MIXED)
    return list(llm.prompts), llm.kwargs[0]["system"] or ""


async def test_flag_zero_and_shadow_are_byte_identical_with_passthrough_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = await _prompts_for(monkeypatch, None, None)
    assert await _prompts_for(monkeypatch, "0", "0") == base
    assert await _prompts_for(monkeypatch, "shadow", "shadow") == base


@pytest.mark.parametrize(
    "text, restored",
    [
        ("Between 3 and 7 million devices", "300万〜700万"),
        ("up to 2-3 billion records", "20億〜30億"),
        ("lost $1-2 billion", "10億〜20億ドル"),
    ],
)
def test_range_quantity_is_one_slot_converted_on_both_sides(text: str, restored: str) -> None:
    assert [s.restored for s in find_quantity_spans(text)] == [restored]
    slotted = apply_slots(text, identifiers=False, quantities=True)
    assert slotted.text.count("⟦Q") == 1 and "3 and" not in slotted.text


def test_version_like_number_before_scale_word_or_times_is_not_an_identifier() -> None:
    text = "A patch for 2.5 million devices. The load rose 2.5 times. Fixed in version 2.5."
    spans = find_identifier_spans(text)
    assert [(s.start, text[s.start : s.end]) for s in spans] == [(text.rindex("2.5"), "2.5")]


def test_identifier_only_flag_leaves_scale_text_alone() -> None:
    slotted = apply_slots("A patch for 2.5 million devices.", identifiers=True, quantities=False)
    assert slotted.slots == () and "2.5 million" in slotted.text


def test_parenthesized_q1_in_source_is_not_mistaken_for_a_slot() -> None:
    src = "Strong (Q1) revenue of $5 million and 100 billion yen"
    slotted = apply_slots(src, identifiers=False, quantities=True)
    out = restore_slots(slotted, "好調な（Q1）売上は ⟦Q1⟧ ドル、⟦Q2⟧ 円")
    assert "（Q1）" in out.text and out.lost_quantities == 0
    # 原文に無い崩れ (括弧つき) で本物の枠が出力に無いときだけ直す
    plain = apply_slots("Revenue of $5 million", identifiers=False, quantities=True)
    assert "500万" in restore_slots(plain, "売上は （Q1）").text


@pytest.mark.parametrize("text", ["$5 million USD", "€100 billion euros"])
def test_currency_symbol_and_word_do_not_double(text: str) -> None:
    (span,) = find_quantity_spans(text)
    assert "ドル" not in span.restored and "ユーロ" not in span.restored


def test_bare_slot_names_are_put_back_but_source_q1_is_kept() -> None:
    slotted = apply_slots("Fix CVE-2026-100001 now.", identifiers=True, quantities=False)
    assert restore_slots(slotted, "今すぐ I1 を修正").text == "今すぐ CVE-2026-100001 を修正"
    src = "Q1 revenue was 5 million and CVE-2026-100001"
    both = apply_slots(src, identifiers=True, quantities=True)
    out = restore_slots(both, "Q1 の売上、CVE は I1")
    assert "CVE-2026-100001" in out.text and out.text.startswith("Q1 の売上")


def test_european_date_and_url_internals_are_not_identifiers() -> None:
    text = (
        "On 12.11.2026 it used http://203.0.113.9/a.cgi and CVE-2026-100001 then cve-2026-100001."
    )
    assert _values(text) == ["CVE-2026-100001", "cve-2026-100001"]


async def test_slot_failures_fall_back_to_plain_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSLATE_IDENTIFIER_SLOTS", "1")
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "0")
    source = f"{PROSE}CVE-2026-123639 was fixed."

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("boom")

    with monkeypatch.context() as m:
        m.setattr(body_translator, "apply_slots", boom)
        llm = FakeLLM(["訳 A"])
        assert await translate_body(llm, source) == "訳 A"
        assert source in llm.prompts[0]
    with monkeypatch.context() as m:
        m.setattr(body_translator, "restore_slots", boom)
        llm2 = FakeLLM(["⟦I1⟧ の訳", "平文の訳"])
        assert await translate_body(llm2, source) == "平文の訳"


async def test_shadow_failure_does_not_break_translation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSLATE_IDENTIFIER_SLOTS", "shadow")
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "0")

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(body_translator, "apply_slots", boom)
    assert await translate_body(FakeLLM(["訳"]), f"{PROSE}CVE-2026-123639.") == "訳"


async def test_shadow_counts_each_flag_separately(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, object]] = []
    monkeypatch.setattr(
        body_translator._log, "info", lambda event, **kw: seen.append({"event": event, **kw})
    )
    monkeypatch.setenv("TRANSLATE_IDENTIFIER_SLOTS", "1")
    monkeypatch.setenv("TRANSLATE_QUANTITY_SLOTS", "shadow")
    monkeypatch.setenv("TRANSLATE_RETAIN_PASSTHROUGH", "0")
    llm = FakeLLM(["⟦I1⟧ の訳"])
    await translate_body(llm, f"{PROSE}CVE-2026-123639 cost 100 billion euros.")
    row = next(r for r in seen if r["event"] == "translate_identifier_slots")
    assert row["identifiers"] == 1 and row["quantities"] == 1
    assert "100 billion" in llm.prompts[0]  # 数量は shadow = LLM の入力は不変
