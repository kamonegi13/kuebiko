"""記事末尾に混入する定型 CTA・画像クレジット行を保守的に除く純粋関数ヘルパ。

散文や関連記事見出しは誤削除を避けるため対象外とし、末尾から連続する明白な
SNS フォロー定型文・購読案内・空の画像クレジット行だけを除く。
"""

from __future__ import annotations

import re

_TRAILING_BOILERPLATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^Follow us on Google News,\s*LinkedIn,\s*and X\b.*$", re.IGNORECASE),
    re.compile(
        r"^To get notified about new publications\b.*follow us on LinkedIn\b.*$",
        re.IGNORECASE,
    ),
    re.compile(r"^Visit gbhackers\.com and follow us on LinkedIn\b.*$", re.IGNORECASE),
    re.compile(r"^Subscribe to our breaking news e-mail alert\b.*$", re.IGNORECASE),
    re.compile(r"^圖片來源[:：]\s*$"),
    re.compile(r"^图片来源[:：]\s*$"),
)


def is_boilerplate_line(line: str) -> bool:
    """1 行が明白な定型フッター (SNS フォロー CTA / 空の画像クレジット) か。"""
    s = line.strip()
    if not s:
        return False
    return any(p.match(s) for p in _TRAILING_BOILERPLATE_PATTERNS)


def strip_trailing_boilerplate(text: str) -> tuple[str, int]:
    """末尾から連続する定型フッター行 (と空行) を除く。(整形後テキスト, 除去行数)。"""
    lines = text.splitlines()
    removed = 0
    end = len(lines)
    while end > 0:
        cur = lines[end - 1]
        if not cur.strip():
            end -= 1
            continue
        if is_boilerplate_line(cur):
            removed += 1
            end -= 1
            continue
        break
    if not removed:
        return text, 0
    return "\n".join(lines[:end]).rstrip(), removed


__all__ = ["is_boilerplate_line", "strip_trailing_boilerplate"]
