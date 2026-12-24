"""中国語の文字列らしさの決定論判定 (2026-11-28、出力監査 P14)。

見出しの和訳が、中国語 (台湾の媒体) を「漢字だから日本語」とみなして素通ししていた
(11-26〜28 の配信 610 件のうち 7 件)。日本語はほぼ必ずひらがな・カタカナを含むので、
かなが無く漢字が続く文字列は中国語か漢字だけの日本語。そのうち中国語と読める印を持つものを
``looks_chinese`` が返す。

印 (どれか): JIS X 0208 に無い漢字 (簡体字・台湾の異体字)・日本語の見出しでは使わない
助詞的な字 (與為將並於針藉們這從來會對)・全角のコンマ/セミコロン (，；)。
印が無くても、かな無しで漢字が 12 字以上かつ文字の 6 割以上なら (日本語の見出しで
かなが全く無いのは稀) 中国語とみなす。漢字だけの短い日本語の見出し (「第2回 米中会議」型) は
当たらない。
"""

from __future__ import annotations

import re

_HAN_RE = re.compile(r"[一-鿿]")
_KANA_RE = re.compile(r"[぀-ゟ゠-ヿｦ-ﾟ]")
_CHINESE_MARK_CHARS = frozenset("與為將並於針藉們這從來會對")
_CHINESE_MARK_BIGRAMS = frozenset(
    {
        "美國",
        "臺灣",
        "台灣",
        "中國",
        "歐盟",
        "發布",
        "資訊",
        "資安",
        "網路",
        "駭客",
        "漏洞",
        "修補",
        "外洩",
        "使用者",
        "憑證",
        "帳號",
        "密碼",
        "軟體",
        "硬體",
        "雲端",
        "防火牆",
        "零時差",
        "惡意",
        "勒索",
        "伺服器",
    }
)
_CHINESE_PUNCT = ("，", "；")
#: 印が無い場合の下限 (漢字の数・漢字の割合)
_WEAK_MIN_HAN = 12
_WEAK_MIN_RATIO = 0.6
#: 印がある場合の漢字の数の下限 (数文字の固有名詞を誤検出しない)
_STRONG_MIN_HAN = 4


def _is_outside_jis(char: str) -> bool:
    try:
        char.encode("shift_jis")
    except UnicodeEncodeError:
        return True
    return False


def looks_chinese(text: str) -> bool:
    """かなを含まず、中国語と読める文字列なら True (空・かな入りは False)。"""
    if not text or _KANA_RE.search(text):
        return False
    han = _HAN_RE.findall(text)
    if len(han) < _STRONG_MIN_HAN:
        return False
    if any(p in text for p in _CHINESE_PUNCT):
        return True
    if any(c in _CHINESE_MARK_CHARS or _is_outside_jis(c) for c in han):
        return True
    if any(bg in text for bg in _CHINESE_MARK_BIGRAMS):
        return True
    significant = [c for c in text if not c.isspace() and not c.isdigit()]
    return len(han) >= _WEAK_MIN_HAN and len(han) / max(len(significant), 1) >= _WEAK_MIN_RATIO


__all__ = ["looks_chinese"]
