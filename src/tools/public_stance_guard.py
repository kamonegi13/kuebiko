# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""公開面に運用者の立場の文を出さない関門 (2026-11-28、出力監査 P11)。

生成物の一部 (事象ニュース・台帳の含意など) に、プロンプトの運用者ペルソナ由来の「運用者の立場から見た」
文が混ざり、匿名の公開面に出ていた。立場を表す語は運用者の帰属に関わるので、**公開リポには書かない**:
型 (正規表現) はローカル上書き層 ``config/local/public_stance_patterns.txt`` (gitignore) にだけ置く。
ファイルが無ければ何もしない (公開版の利用者には関係が無い)。

書き出し (``scripts/export_public_site.py`` / ``scripts/export_mirror.py``) が、全ての文字列の値から
型に当たる**文**を落とす。文の区切りは「。」と改行。当たった件数だけを返し、文そのものはログに出さない。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from src.local_overlay import local_path

PATTERNS_FILE = "public_stance_patterns.txt"
_SENTENCE = re.compile(r"[^。\n]*(?:。|\n|$)")
#: 配信した Discord のメッセージへのリンク (サーバー・チャンネルの id を含む運用の内部情報)。
#: 公開面には値の形で出さない (11-28 出力監査 P1-2: 記事の discord_url・振り返りの本文に出ていた)
DISCORD_LINK = re.compile(r"<?https?://(?:ptb\.|canary\.)?discord(?:app)?\.com/channels/[0-9/]+>?")


def scrub_internal_links(payload: Any) -> tuple[Any, int]:
    """全ての文字列の値から Discord のメッセージへのリンクを消した新しい構造と、消した数。"""
    if isinstance(payload, str):
        out, n = DISCORD_LINK.subn("", payload)
        return out, n
    if isinstance(payload, dict):
        total = 0
        d: dict[Any, Any] = {}
        for key, value in payload.items():
            d[key], n = scrub_internal_links(value)
            total += n
        return d, total
    if isinstance(payload, list):
        total = 0
        items: list[Any] = []
        for value in payload:
            new, n = scrub_internal_links(value)
            items.append(new)
            total += n
        return items, total
    return payload, 0


@lru_cache(maxsize=1)
def load_patterns() -> tuple[re.Pattern[str], ...]:
    """ローカル層の型 (1 行 1 正規表現、# で始まる行は注釈)。無ければ空。"""
    path = local_path(PATTERNS_FILE)
    if not path.exists():
        return ()
    lines = path.read_text(encoding="utf-8").splitlines()
    return tuple(
        re.compile(x.strip()) for x in lines if x.strip() and not x.lstrip().startswith("#")
    )


def strip_text(text: str, patterns: Sequence[re.Pattern[str]]) -> tuple[str, int]:
    """型に当たる文を落とした文字列と、落とした文の数。"""
    if not patterns or not text:
        return text, 0
    kept: list[str] = []
    dropped = 0
    for sentence in _SENTENCE.findall(text):
        if sentence and any(p.search(sentence) for p in patterns):
            dropped += 1
            continue
        kept.append(sentence)
    return ("".join(kept).strip() if dropped else text), dropped


def strip_payload(
    payload: Any, patterns: Sequence[re.Pattern[str]] | None = None
) -> tuple[Any, int]:
    """入れ子の構造の全ての文字列の値に ``strip_text`` を当てた新しい構造と、落とした文の総数。"""
    pats = load_patterns() if patterns is None else tuple(patterns)
    if not pats:
        return payload, 0
    if isinstance(payload, str):
        return strip_text(payload, pats)
    if isinstance(payload, dict):
        total = 0
        out: dict[Any, Any] = {}
        for key, value in payload.items():
            new, n = strip_payload(value, pats)
            out[key] = new
            total += n
        return out, total
    if isinstance(payload, list):
        total = 0
        items: list[Any] = []
        for value in payload:
            new, n = strip_payload(value, pats)
            items.append(new)
            total += n
        return items, total
    return payload, 0


__all__ = [
    "DISCORD_LINK",
    "PATTERNS_FILE",
    "load_patterns",
    "scrub_internal_links",
    "strip_payload",
    "strip_text",
]
