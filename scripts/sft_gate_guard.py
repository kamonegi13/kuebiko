"""評価からの除外 (guard) の完全一致の当て方 (n20 の組み立て D4、2026-10-28 と同じ)。

旧方式 (部分一致) は定型の見出しや候補の要約の中に評価記事の見出しが現れるだけで行を落とす。
完全一致 = article_id (meta.article_ids と user の article_id 行) が guard の id 集合に一致、
または user の候補の見出し行 (``[N] **見出し** (``) が guard の title 集合に一致する。
"""

from __future__ import annotations

import re
from collections.abc import Iterable

HEAD = re.compile(r"^\[\d+\] \*\*(.*?)\*\* \(", re.M)
ART_ID = re.compile(r"^\s*article_id: (\S+)\s*$", re.M)


def headlines(user: str) -> list[str]:
    return [h.strip() for h in HEAD.findall(user)]


def user_article_ids(user: str) -> list[str]:
    return ART_ID.findall(user)


def guard_hit(
    user: str, article_ids: Iterable[str], guard_ids: set[str], guard_titles: set[str]
) -> str | None:
    """guard に当たる理由 (``id:<id>`` / ``title:<見出し>``)。当たらなければ None。"""
    for a in [*article_ids, *user_article_ids(user)]:
        if a in guard_ids:
            return f"id:{a}"
    for h in headlines(user):
        if h in guard_titles:
            return f"title:{h}"
    return None
