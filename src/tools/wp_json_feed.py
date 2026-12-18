"""WordPress REST API (``/wp-json/wp/v2/posts``) の応答を feedparser 互換の entry に変換する。

RSS の ``/feed/`` が Cloudflare のチャレンジ等で取れないが REST API は開いているサイト
(2026-12-18: Jamestown) のために、購読 URL に REST の投稿一覧を指定できるようにする。
取得は通常の feed と同じ段階的エスカレーション (fetch_policy) を通り、ここは**形の変換だけ**。

変換先は ``direct_rss_source._entry_to_article`` が読む欄 (link / title / summary /
published_parsed / id)。HTML の本文は summary に入れ、タグの除去は下流の既存処理に任せる。
"""

from __future__ import annotations

import html
import json
import re
import time
from typing import Any

from src.logging_config import get_logger

_log = get_logger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")
_DATE_FORMATS = ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z")


def looks_like_json(body: bytes) -> bool:
    """先頭の空白を除いて ``[`` か ``{`` で始まれば JSON の候補 (feed は ``<`` で始まる)。"""
    return body.lstrip()[:1] in (b"[", b"{")


def _rendered(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("rendered")
    return value if isinstance(value, str) else ""


def _title(value: Any) -> str:
    return html.unescape(_TAG_RE.sub("", _rendered(value))).strip()


def _published(post: dict[str, Any]) -> tuple[time.struct_time, str] | None:
    """date_gmt (UTC) を優先し、無ければ date (サイトの時間帯は不明なので使わない)。"""
    raw = post.get("date_gmt")
    if not isinstance(raw, str) or not raw:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return time.strptime(raw, fmt), f"{raw}+00:00" if "+" not in raw[10:] else raw
        except ValueError:
            continue
    return None


def wp_json_entries(body: bytes) -> list[dict[str, Any]] | None:
    """REST の投稿一覧を entry の list にする。WordPress の投稿一覧でなければ None。"""
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, list) or not data or not all(isinstance(p, dict) for p in data):
        return None
    if not all("link" in p and "title" in p for p in data):
        return None
    entries: list[dict[str, Any]] = []
    for post in data:
        link = post.get("link")
        if not isinstance(link, str) or not link:
            continue
        entry: dict[str, Any] = {
            "link": link,
            "title": _title(post.get("title")),
            "summary": _rendered(post.get("content")) or _rendered(post.get("excerpt")),
        }
        guid = _rendered(post.get("guid"))
        if guid:
            entry["id"] = guid
        parsed = _published(post)
        if parsed is not None:
            entry["published_parsed"], entry["published"] = parsed
        entries.append(entry)
    _log.info("wp_json_entries", count=len(entries))
    return entries or None
