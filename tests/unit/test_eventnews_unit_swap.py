# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""事象ニュースの金額の単位の取り違えの直し (EVENTNEWS_UNIT_SWAP_FIX、2026-11-28)。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.eventnews import unit_swap as us
from src.eventnews.models import EventNewsDraft, FactItem, MemberArticle

# 11-28 監査の実例の型 (集約アカウントの投稿)
_SRC = (
    "North Korean hackers just moved $35.52 million in Ethereum through THORChain "
    "& still hold $1.895 Billion in $ETH & $BTC.\n"
    "🔹 $27.66M in ETH reportedly routed through THORChain."
)


def _member(body: str) -> MemberArticle:
    return MemberArticle(
        article_id="a1",
        title="t",
        url="https://kuebiko.example/a",
        feed_title="f",
        feed_url="https://kuebiko.example/feed",
        host="kuebiko.example",
        importance="high",
        category="crypto",
        status="posted",
        anchor_ts=datetime(2026, 11, 27, tzinfo=UTC),
        summary="",
        body=body,
        entities=frozenset(),
    )


def test_source_amounts_reads_dollar_and_crypto_forms() -> None:
    dollars, crypto = us.source_amounts([_SRC, "They stole 1,200 ETH and 3 BTC."])
    assert 27.66e6 in dollars and 35.52e6 in dollars and 1.895e9 in dollars
    assert crypto == {"ETH": (1200.0,), "BTC": (3.0,)}


def test_dollar_amount_written_as_eth_is_rewritten() -> None:
    dollars, crypto = us.source_amounts([_SRC])
    text, n = us.fix_text("移動額は 3,552 万ドル、2,766 万 ETH と食い違う。", dollars, crypto)
    assert n == 1
    assert text == "移動額は 3,552 万ドル、2,766 万ドル相当の ETH と食い違う。"


def test_real_crypto_quantity_is_untouched() -> None:
    dollars, crypto = us.source_amounts(["They stole 1,200 ETH worth $4.1 million."])
    text, n = us.fix_text("1,200 ETH (410 万ドル相当) が盗まれた。", dollars, crypto)
    assert n == 0 and text == "1,200 ETH (410 万ドル相当) が盗まれた。"


def test_ambiguous_value_present_in_both_units_is_untouched() -> None:
    dollars, crypto = us.source_amounts(["$500 moved; separately 500 ETH were frozen."])
    assert us.fix_text("500 ETH が凍結された。", dollars, crypto) == ("500 ETH が凍結された。", 0)


def test_crypto_quantity_written_as_dollars_is_rewritten() -> None:
    dollars, crypto = us.source_amounts(["The attacker drained 12,500 ETH from the bridge."])
    text, n = us.fix_text("攻撃者は 1 万 2,500 ドルを流出させた。1.25 万ドルが…", dollars, crypto)
    # 「1 万 2,500」は複合数詞で値を作らない (誤りより取り逃し)。「1.25 万ドル」は直す
    assert n == 1 and "1.25 万 ETH" in text


def test_value_not_in_source_is_untouched() -> None:
    dollars, crypto = us.source_amounts([_SRC])
    assert us.fix_text("100 ETH が送られた。", dollars, crypto)[1] == 0


def _draft() -> EventNewsDraft:
    return EventNewsDraft(
        headline="北朝鮮系が ETH を移動",
        bluf="THORChain 経由の移動は 3,552 万ドル、2,766 万 ETH と報道により食い違う。",
        key_points=["2,766 万 ETH が THORChain 経由で送られたとされる。"],
        facts=[FactItem(text="2,766 万 ETH が送られた。", source_index=1, paragraph=1)],
        caveats=[],
        discrepancies=[],
        unknowns=[],
    )


@pytest.mark.parametrize("mode", ["0", "", "bogus"])
def test_mode_off_does_nothing(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setenv(us.MODE_ENV, mode)
    draft = _draft()
    assert us.apply_unit_swap_fix(draft, [_member(_SRC)]) == (draft, 0)


def test_mode_shadow_counts_without_changing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(us.MODE_ENV, "shadow")
    draft = _draft()
    out, n = us.apply_unit_swap_fix(draft, [_member(_SRC)])
    assert out is draft and n == 3


def test_mode_on_fixes_all_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(us.MODE_ENV, "1")
    out, n = us.apply_unit_swap_fix(_draft(), [_member(_SRC)])
    assert n == 3
    assert "2,766 万ドル相当の ETH" in out.bluf
    assert out.key_points[0].startswith("2,766 万ドル相当の ETH")
    assert out.facts[0].text.startswith("2,766 万ドル相当の ETH")
    assert out.facts[0].source_index == 1


def test_japanese_crypto_quantity_after_kanji_is_read() -> None:
    # 「約4.6万USDT」— 直前が漢字 (Python の \w に当たる) でも数量として読む (誤直しの実例)
    dollars, crypto = us.source_amounts(["約4.6万USDTと25ETH（約4.3万ドル）、ほかに$46,000"])
    assert crypto["USDT"] == (46000.0,)
    assert us.fix_text("約4.6 万 USDT と 25 ETH", dollars, crypto)[1] == 0
