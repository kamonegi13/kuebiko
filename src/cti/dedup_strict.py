"""配信直前の重複判定の厳格化ヘルパ (2026-12-25 一本化・常時 ON)。

- 主たる被害組織 (列の先頭) どうしの一致・一覧 (``VICTIM_LISTING_MIN`` 以上) 除外・
  ``roundup`` / ``stats`` 根の除外
- 全 4 層で配信済み根 (``posted_channel IS NOT NULL``) のみに限定し、抑止した記事の
  同一 run 内の鍵を ``forget_roots`` で外す
(旧 ``DEDUP_VICTIM_PRIMARY`` / ``DEDUP_ROOT_DELIVERED`` / ``DEDUP_VICTIM_ORG_V2`` を統合。)
"""

from __future__ import annotations

from collections.abc import Iterator, MutableMapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

#: 被害組織がこの数以上の記事 (一覧・リークサイトの掲載・まとめ) は victim_org 層で照合しない
VICTIM_LISTING_MIN = 3
#: 根がこの種別なら victim_org 層で抑止しない (中の 1 件の記事と同じ内容ではない)
ROOT_EXEMPT_KINDS: frozenset[str] = frozenset({"roundup", "stats"})

_QUIET: ContextVar[bool] = ContextVar("dedup_logs_quiet", default=False)


@contextmanager
def quiet_dedup_logs() -> Iterator[None]:
    """影の計算の間、重複判定の各層の info ログを出さない (本番の判定のログと二重にしない)。"""
    token = _QUIET.set(True)
    try:
        yield
    finally:
        _QUIET.reset(token)


def dedup_logs_quiet() -> bool:
    """``quiet_dedup_logs`` の中か。"""
    return _QUIET.get()


@dataclass(frozen=True)
class DedupStrictOptions:
    """ゲートの厳格化の組。既定 = 一本化後の常時 ON 規則。"""

    root_delivered: bool = True
    victim_primary: bool = True

    @property
    def is_default(self) -> bool:
        return self.root_delivered and self.victim_primary


def _norm(name: str) -> str:
    return (name or "").strip().lower()


def clean_victims(victims: object) -> list[str]:
    """被害組織の列を空白除去・空要素除去・重複除去 (順序保持) する。"""
    if not isinstance(victims, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for v in victims:
        n = _norm(str(v))
        if n and n not in seen:
            seen.add(n)
            out.append(str(v).strip())
    return out


def is_listing(victims: Sequence[str]) -> bool:
    """被害組織が一覧の規模 (``VICTIM_LISTING_MIN`` 以上) か。"""
    return len(victims) >= VICTIM_LISTING_MIN


def primary_victims_match(
    new_victims: Sequence[str], root_victims: Sequence[str], root_kind: str | None
) -> bool:
    """新しい記事と根が、主たる被害組織どうしで一致するか (抑止してよいか)。"""
    if not new_victims or not root_victims:
        return False
    if is_listing(new_victims) or is_listing(root_victims):
        return False
    if (root_kind or "") in ROOT_EXEMPT_KINDS:
        return False
    return _norm(new_victims[0]) == _norm(root_victims[0])


def forget_roots(seen: MutableMapping[str, str] | set[str], art_id: str) -> None:
    """同じ run の鍵のうち、抑止された記事 ``art_id`` が登録したものを消す。

    鍵 → 最初に通った記事 id の写像は setdefault で作るので、値が ``art_id`` の鍵は
    この記事が初めて登録したもの。抑止された記事は配信されないので根にしない。
    set (根の id を持たない後方互換の形) は何もしない。
    """
    if not isinstance(seen, MutableMapping):
        return
    for key in [k for k, v in seen.items() if v == art_id]:
        del seen[key]


__all__ = [
    "ROOT_EXEMPT_KINDS",
    "VICTIM_LISTING_MIN",
    "DedupStrictOptions",
    "clean_victims",
    "dedup_logs_quiet",
    "forget_roots",
    "is_listing",
    "primary_victims_match",
    "quiet_dedup_logs",
]
