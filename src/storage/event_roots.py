"""事象の統合連鎖 (``event_items.merged_into``) を最後までたどって根を求める共有ヘルパ (M9/M10)。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

#: 吸収の連鎖 (A→B→C…) をたどる上限。循環の保険でもある
MAX_ROOT_HOPS = 8
_CHUNK = 400


def _merged_into_map(conn: Any, start: set[str]) -> dict[str, str]:
    """``start`` から ``merged_into`` を ``MAX_ROOT_HOPS`` 段まで引いた item → 親の対応。"""
    parent: dict[str, str] = {}
    frontier = set(start)
    for _ in range(MAX_ROOT_HOPS):
        todo = sorted(frontier - parent.keys())
        if not todo:
            break
        nxt: set[str] = set()
        for i in range(0, len(todo), _CHUNK):
            chunk = todo[i : i + _CHUNK]
            ph = ",".join("?" for _ in chunk)
            for r in conn.execute(
                f"SELECT id, merged_into FROM event_items WHERE id IN ({ph})",  # noqa: S608
                chunk,
            ).fetchall():
                if r["merged_into"]:
                    parent[str(r["id"])] = str(r["merged_into"])
                    nxt.add(str(r["merged_into"]))
                else:
                    parent.setdefault(str(r["id"]), "")
        frontier = nxt
    return parent


def _follow(parent: dict[str, str], item_id: str) -> str:
    cur = item_id
    for _ in range(MAX_ROOT_HOPS):
        nxt = parent.get(cur, "")
        if not nxt:
            return cur
        cur = nxt
    return cur


def item_roots(conn: Any, item_ids: Sequence[str]) -> dict[str, str]:
    """item_id → merged_into を最後までたどった根。入力の全 id が鍵になる。"""
    ids = list(dict.fromkeys(item_ids))
    if not ids:
        return {}
    parent = _merged_into_map(conn, set(ids))
    return {i: _follow(parent, i) for i in ids}


def article_roots(conn: Any, article_ids: Sequence[str]) -> dict[str, str]:
    """article_id → 事象の根。事象に無い記事は欠ける。複数なら id の小さい方。"""
    ids = list(dict.fromkeys(article_ids))
    if not ids:
        return {}
    item_of: dict[str, set[str]] = {}
    for i in range(0, len(ids), _CHUNK):
        chunk = ids[i : i + _CHUNK]
        ph = ",".join("?" for _ in chunk)
        for r in conn.execute(
            "SELECT article_id, item_id FROM event_item_members"  # noqa: S608
            f" WHERE article_id IN ({ph})",
            chunk,
        ).fetchall():
            item_of.setdefault(str(r["article_id"]), set()).add(str(r["item_id"]))
    parent = _merged_into_map(conn, {it for s in item_of.values() for it in s})
    return {aid: min(_follow(parent, it) for it in items) for aid, items in item_of.items()}


__all__ = ["MAX_ROOT_HOPS", "_follow", "_merged_into_map", "article_roots", "item_roots"]
