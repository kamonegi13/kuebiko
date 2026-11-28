"""配信直前の重複判定の根の厳格化 (2026-11-28、配信面の監査 P1・P2)。

2 つの旗 (どちらも ``0`` / ``shadow`` / ``1``、コードの既定 0 = 従来と同一):

- ``DEDUP_VICTIM_PRIMARY`` (P1): victim_org 層は新しい記事の**主たる被害組織** (被害組織の列の
  先頭) と根の主たる被害組織 (保存順の先頭) が一致するときだけ抑止する。従来は列の**どれか**が
  根の列の**どれか**と一致すれば抑止し、本文で触れた委託先・子会社・一覧の掲載組織で別の
  被害の大きな記事が消えていた (48 件中 9〜10 件)。どちらかの被害組織が
  ``VICTIM_LISTING_MIN`` 以上 (一覧・掲載・まとめ) なら照合しない。根の種別が roundup / stats
  なら抑止しない (まとめ記事の免除は stats に効いていなかった)。
- ``DEDUP_ROOT_DELIVERED`` (P2): 4 層すべてで、根の候補を**実際に配信した記事**
  (``posted_channel IS NOT NULL``) に限る。抑止された記事も status='posted' で分析に残るため、
  誤って抑止された記事が次の記事の根になり、同じ事象が一度も配信されない連鎖が起きていた。
  同じ run の中の鍵も、抑止された記事が登録したものは根にしない (``forget_roots``)。

``shadow`` は判定を変えず、厳格な判定を別に計算してログ ``dedup_strict_shadow`` に出す
(``src/pipeline/dedup_strict_shadow.py``)。影の計算の間は各層のログ (``*_dedup_skipped`` 等と
``DEDUP_VICTIM_ORG_V2`` / ``DEDUP_CVE_SET`` の影の記録) を ``quiet_dedup_logs`` で黙らせる —
本番の判定のログと二重にならないように。

``src/cti/dedup_v2.py`` (``DEDUP_VICTIM_ORG_V2`` / ``DEDUP_CVE_SET``) との組み合わせの順序は
``src/cti/identity_dedup.py`` の冒頭に書く。
"""

from __future__ import annotations

import os
from collections.abc import Iterator, MutableMapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

VICTIM_PRIMARY_ENV = "DEDUP_VICTIM_PRIMARY"
ROOT_DELIVERED_ENV = "DEDUP_ROOT_DELIVERED"
MODE_OFF = "0"
MODE_SHADOW = "shadow"
MODE_ON = "1"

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


def _mode(name: str) -> str:
    raw = os.environ.get(name, MODE_OFF).strip().lower()
    if raw in ("1", "on", "true"):
        return MODE_ON
    if raw == MODE_SHADOW:
        return MODE_SHADOW
    return MODE_OFF


@dataclass(frozen=True)
class DedupStrictOptions:
    """ゲートの厳格化の組。既定 = 従来の判定。"""

    root_delivered: bool = False
    victim_primary: bool = False

    @property
    def is_default(self) -> bool:
        return not (self.root_delivered or self.victim_primary)


def primary_options() -> DedupStrictOptions:
    """本番の判定に使う組 (旗が ``1`` のものだけ)。"""
    return DedupStrictOptions(
        root_delivered=_mode(ROOT_DELIVERED_ENV) == MODE_ON,
        victim_primary=_mode(VICTIM_PRIMARY_ENV) == MODE_ON,
    )


def shadow_options() -> DedupStrictOptions | None:
    """影で計算する組 (旗が ``shadow`` か ``1``)。本番の組と同じなら None (計算しない)。"""
    shadow = DedupStrictOptions(
        root_delivered=_mode(ROOT_DELIVERED_ENV) != MODE_OFF,
        victim_primary=_mode(VICTIM_PRIMARY_ENV) != MODE_OFF,
    )
    return None if shadow == primary_options() else shadow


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


def forget_set_roots(seen_sets: list[tuple[str, frozenset[str]]], art_id: str) -> None:
    """同じ run の CVE 群の記憶 (``DEDUP_CVE_SET``) から、抑止された記事 ``art_id`` の分を消す。"""
    seen_sets[:] = [(root, cves) for root, cves in seen_sets if root != art_id]


__all__ = [
    "MODE_OFF",
    "MODE_ON",
    "MODE_SHADOW",
    "ROOT_DELIVERED_ENV",
    "ROOT_EXEMPT_KINDS",
    "VICTIM_LISTING_MIN",
    "VICTIM_PRIMARY_ENV",
    "DedupStrictOptions",
    "clean_victims",
    "dedup_logs_quiet",
    "forget_roots",
    "forget_set_roots",
    "is_listing",
    "primary_options",
    "primary_victims_match",
    "quiet_dedup_logs",
    "shadow_options",
]
