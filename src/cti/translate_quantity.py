"""翻訳の数量の枠: 「数 + 桁の語・通貨記号」を日本語の位取りへコードが換算する。

背景 (docs/replay_prereg/translate_prod_1212.md §7): 翻訳の重い誤りの一部は数量の桁の取り違え
(``100 billion euros`` → ``100億ユーロ`` = 10 倍)。LLM は文だけを書き、数量はコードが決める。

換算表は固定の数学 (thousand=10^3, million=10^6, billion=10^9, trillion=10^12。K/M/B の略記も)
で、辞書ではない。換算できない形 (桁の語の無い数・曖昧な記号) は枠にしない。
単位の語 (ユーロ・件・人 等) は枠の外に残し、LLM が訳す。通貨記号 ($ € £) は枠に含めて
換算後の文字列へ (``$27.66M`` → ``2,766万ドル``)。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_BEFORE = r"(?<![\w.,])"
_WORDS_RE = re.compile(
    rf"{_BEFORE}(?P<cur>[$€£])?(?P<num>{_NUM})\s+(?P<scale>thousand|million|billion|trillion)\b",
    re.IGNORECASE,
)
_SEP = r"\s*(?:-|–|—|to|and|or)\s*"
# 範囲 (3 and 7 million / 2-3 billion / $1-2 billion): 前の数も同じ桁。1 つの枠で両側を換算する
_RANGE_RE = re.compile(
    rf"{_BEFORE}(?P<cur>[$€£])?(?P<num>{_NUM}){_SEP}[$€£]?(?P<num2>{_NUM})\s*"
    r"(?P<scale>thousand|million|billion|trillion)\b",
    re.IGNORECASE,
)
_RANGE_ABBR_RE = re.compile(
    rf"{_BEFORE}(?P<cur>[$€£])(?P<num>{_NUM}){_SEP}[$€£]?(?P<num2>{_NUM})"
    r"(?P<scale>bn|mn|k|m|b)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# 直後に通貨の語があれば記号の通貨名は付けない (``$5 million USD`` → 二重にしない)
_CURRENCY_WORD_RE = re.compile(
    r"\s*(?:USD|EUR|GBP|JPY|CAD|AUD|dollars?|euros?|pounds?|yen)\b", re.IGNORECASE
)
_ABBR_RE = re.compile(
    rf"{_BEFORE}(?P<cur>[$€£])(?P<num>{_NUM})(?P<scale>bn|mn|k|m|b)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_SCALES: dict[str, int] = {
    "thousand": 3,
    "k": 3,
    "million": 6,
    "mn": 6,
    "m": 6,
    "billion": 9,
    "bn": 9,
    "b": 9,
    "trillion": 12,
}
_CURRENCY_JA = {"$": "ドル", "€": "ユーロ", "£": "ポンド"}
_UNITS: tuple[tuple[int, str], ...] = ((12, "兆"), (8, "億"), (4, "万"))


@dataclass(frozen=True)
class QuantitySpan:
    start: int
    end: int
    original: str
    restored: str  # 日本語の位取りへ換算した文字列 (通貨記号があれば通貨名つき)


def _plain(value: Decimal) -> str:
    """指数表記を避け、末尾の 0 を落とした桁区切りつきの文字列にする。"""
    text = format(value.normalize(), "f")
    whole, _, frac = text.partition(".")
    grouped = f"{int(whole):,}"
    return f"{grouped}.{frac}" if frac else grouped


def to_japanese_quantity(num: str, scale: str, currency: str = "") -> str | None:
    """``("100", "billion")`` → ``"1,000億"``。換算できなければ None。"""
    exp = _SCALES.get(scale.lower())
    if exp is None:
        return None
    try:
        value = Decimal(num.replace(",", "")) * (Decimal(10) ** exp)
    except InvalidOperation:
        return None
    body = _plain(value)
    for unit_exp, unit in _UNITS:
        if value >= Decimal(10) ** unit_exp:
            body = f"{_plain(value / (Decimal(10) ** unit_exp))}{unit}"
            break
    return body + _CURRENCY_JA.get(currency, "")


def _restored(m: re.Match[str], text: str) -> str | None:
    """1 件の一致を日本語の位取りへ。範囲は ``300万〜700万`` の形 (通貨名は後ろの数にだけ)。"""
    cur = m["cur"] or ""
    if _CURRENCY_WORD_RE.match(text, m.end()):
        cur = ""
    num2 = m.groupdict().get("num2")
    if num2 is None:
        return to_japanese_quantity(m["num"], m["scale"], cur)
    first = to_japanese_quantity(m["num"], m["scale"])
    second = to_japanese_quantity(num2, m["scale"], cur)
    return f"{first}〜{second}" if first and second else None


def find_quantity_spans(text: str) -> list[QuantitySpan]:
    """``text`` の中の換算できる数量を位置順に返す (重なりは先に始まる方・長い方)。"""
    spans: list[QuantitySpan] = []
    for pattern in (_RANGE_RE, _RANGE_ABBR_RE, _WORDS_RE, _ABBR_RE):
        for m in pattern.finditer(text):
            restored = _restored(m, text)
            if restored is not None:
                spans.append(QuantitySpan(m.start(), m.end(), m.group(0), restored))
    spans.sort(key=lambda s: (s.start, -(s.end - s.start)))
    kept: list[QuantitySpan] = []
    for span in spans:
        if not kept or span.start >= kept[-1].end:
            kept.append(span)
    return kept
