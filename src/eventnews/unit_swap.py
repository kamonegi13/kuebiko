# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""事象ニュースの金額の単位の取り違えを直す (``EVENTNEWS_UNIT_SWAP_FIX``、2026-11-28)。

docs/output_audit_1128_delivery.md P6。原文「$27.66M in ETH」(ETH で送られた 2,766 万ドル) を
生成が「2,766 万 ETH」と書いた (BLUF と要点の両方)。数量の照合 (``quantities``) は単位に
ETH 等を持たず、事実の逐語 anchor も BLUF・要点には掛からないので、どの関門も見ていなかった。

**直す条件 (決定論・狭い)**: 生成の「<数> <暗号資産の記号>」の値が、原文に**ドル建てでだけ**現れ
(相対 0.5% 以内)、同じ記号の数量としては原文のどこにも無いとき、「<数>ドル相当の <記号>」に直す。
逆向き (生成「<数>ドル」・原文には同じ値が <記号> の数量としてだけ在る) は「<数> <記号>」に直す。
どちらにも在る・どちらにも無い値は触らない (曖昧なら直さない)。

- ``0`` (コードの既定): 何もしない / ``shadow``: 直す件数をログ ``eventnews_unit_swap`` に出すだけ / ``1``: 直す
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from src.eventnews.list_dedup import LIST_FIELDS
from src.eventnews.models import EventNewsDraft, FactItem, MemberArticle
from src.logging_config import get_logger

_log = get_logger(__name__)

MODE_ENV = "EVENTNEWS_UNIT_SWAP_FIX"

#: 取り違えを見る暗号資産の記号 (ドルと並べて報じられる主なもの)。
CRYPTO_SYMBOLS: tuple[str, ...] = ("ETH", "BTC", "USDT", "USDC", "SOL", "XRP", "TRX", "BNB")
_SYM = "|".join(CRYPTO_SYMBOLS)
#: 同じ値とみなす相対誤差 (原文の丸め「27.66M」と生成「2,766 万」の差を吸収する)。
REL_TOLERANCE = 0.005

_NUM = r"(\d[\d,]*(?:\.\d+)?)"
# 生成側 (日本語): 「2,766 万 ETH」「6 億ドル」「3,552万ドル」
_GEN_CRYPTO_RE = re.compile(rf"(?<![\d.,]){_NUM}\s*(万|億)?\s*({_SYM})(?![A-Za-z])")
_GEN_DOLLAR_RE = re.compile(rf"(?<![\d.,$]){_NUM}\s*(万|億)?\s*(?:米)?ドル(?!相当)")
# 原文側 (英語・日本語): 「$27.66M」「$1.895 Billion」「27.66 million dollars」「3,552万ドル」
_SCALE_WORD = r"(k|thousand|m|mn|million|b|bn|billion|万|億)?"
_SRC_DOLLAR_RE = re.compile(
    rf"(?:US\$|\$|USD\s?){_NUM}\s*{_SCALE_WORD}(?![A-Za-z])"
    rf"|{_NUM}\s*{_SCALE_WORD}\s*(?:US dollars|dollars|USD|(?:米)?ドル)",
    re.IGNORECASE,
)
_SRC_CRYPTO_RE = re.compile(
    rf"(?<![$A-Za-z0-9_.,]){_NUM}\s*{_SCALE_WORD}\s*\$?({_SYM})(?![A-Za-z])", re.IGNORECASE
)

_SCALES = {
    "k": 1e3,
    "thousand": 1e3,
    "m": 1e6,
    "mn": 1e6,
    "million": 1e6,
    "b": 1e9,
    "bn": 1e9,
    "billion": 1e9,
    "万": 1e4,
    "億": 1e8,
}


def mode() -> str:
    v = os.environ.get(MODE_ENV, "0").strip().lower()
    return v if v in ("shadow", "1") else "0"


def _value(digits: str, scale: str | None) -> float | None:
    try:
        base = float(digits.replace(",", ""))
    except ValueError:
        return None
    return base * _SCALES.get((scale or "").lower(), 1.0)


def _near(a: float, values: Sequence[float]) -> bool:
    return any(v > 0 and abs(a - v) / v <= REL_TOLERANCE for v in values)


def source_amounts(texts: Sequence[str]) -> tuple[tuple[float, ...], dict[str, tuple[float, ...]]]:
    """原文のドル建ての値と、記号ごとの暗号資産の数量 (純粋関数)。"""
    dollars: list[float] = []
    crypto: dict[str, list[float]] = {}
    for raw in texts:
        text = unicodedata.normalize("NFKC", raw or "")
        for m in _SRC_DOLLAR_RE.finditer(text):
            digits = m.group(1) or m.group(3)
            scale = m.group(2) if m.group(1) else m.group(4)
            v = _value(digits, scale)
            if v is not None:
                dollars.append(v)
        for m in _SRC_CRYPTO_RE.finditer(text):
            v = _value(m.group(1), m.group(2))
            if v is not None:
                crypto.setdefault(m.group(3).upper(), []).append(v)
    return tuple(dollars), {k: tuple(v) for k, v in crypto.items()}


def fix_text(
    text: str, dollars: Sequence[float], crypto: dict[str, tuple[float, ...]]
) -> tuple[str, int]:
    """1 行の直し。(直した文, 直した数)。"""
    n = 0

    def _crypto_to_dollar(m: re.Match[str]) -> str:
        nonlocal n
        v = _value(m.group(1), m.group(2))
        sym = m.group(3)
        if v is None or not _near(v, dollars) or _near(v, crypto.get(sym, ())):
            return m.group(0)
        n += 1
        return f"{m.group(1)}{' ' + m.group(2) if m.group(2) else ''}ドル相当の {sym}"

    def _dollar_to_crypto(m: re.Match[str]) -> str:
        nonlocal n
        v = _value(m.group(1), m.group(2))
        if v is None or _near(v, dollars):
            return m.group(0)
        hits = [s for s, vals in crypto.items() if _near(v, vals)]
        if len(hits) != 1:
            return m.group(0)
        n += 1
        return f"{m.group(1)}{' ' + m.group(2) if m.group(2) else ''} {hits[0]}"

    out = _GEN_CRYPTO_RE.sub(_crypto_to_dollar, text)
    out = _GEN_DOLLAR_RE.sub(_dollar_to_crypto, out)
    return out, n


def _member_texts(members: Sequence[MemberArticle]) -> tuple[str, ...]:
    return tuple(f"{m.title}\n{m.summary}\n{m.body}" for m in members)


def apply_unit_swap_fix(
    draft: EventNewsDraft, members: Sequence[MemberArticle]
) -> tuple[EventNewsDraft, int]:
    """旗に従って下書きを直す。shadow / 0 では draft を変えない (件数だけ数える)。"""
    m = mode()
    if m == "0":
        return draft, 0
    dollars, crypto = source_amounts(_member_texts(members))
    if not dollars and not crypto:
        return draft, 0
    total = 0

    def _fix_item(item: Any) -> Any:
        nonlocal total
        text = item.text if isinstance(item, FactItem) else str(item)
        fixed, k = fix_text(text, dollars, crypto)
        total += k
        if not k:
            return item
        return item.model_copy(update={"text": fixed}) if isinstance(item, FactItem) else fixed

    update: dict[str, Any] = {f: [_fix_item(i) for i in getattr(draft, f)] for f in LIST_FIELDS}
    for field in ("headline", "bluf"):
        fixed, k = fix_text(getattr(draft, field), dollars, crypto)
        total += k
        update[field] = fixed
    if not total:
        return draft, 0
    _log.info("eventnews_unit_swap", mode=m, fixed=total)
    if m != "1":
        return draft, total
    return draft.model_copy(update=update), total


__all__ = ["MODE_ENV", "apply_unit_swap_fix", "fix_text", "mode", "source_amounts"]
