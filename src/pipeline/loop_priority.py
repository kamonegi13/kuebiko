"""RSS ループの処理順 (エイジング) と救済の後段化の **shadow** (2026-11-28、D4 の O2・並び)。

どちらも**配信を変えない記録だけ**。適用 (``=1``) は測定計画 (pipeline_improvements_2026_11_20 の
PLAN.md step 9) の後なので未実装で、``1`` を渡しても shadow に倒す。

- ``RSS_LOOP_PRIORITY=0|shadow``: 新しい並び (重要度 → 配信対象を先 → 繰り越し 2 回以上を先 → 公開の
  古い順) で max_keep 件を選んだ集合と、実際の並び (重要度 → 救済を後) の集合を比べ、
  ログ ``rss_loop_priority_shadow`` に出す。D4 の鍵のうち「取り込みヒント」「源の信頼度ティア」は
  この段では持たないため入れていない (適用前に足す)。
- ``GEO_RESCUE_DEFER=0|shadow``: 救済 (D4 O2) を後段へ回したら空く時間と枠の見積りを
  ログ ``geo_rescue_defer_shadow`` (救済の秒数・救済した件数・うちループの枠に入った件数) に出す。

繰り越し回数は ``rss_carryover`` (URL の sha256 だけを鍵にした小さな表、14 日で消す) で数える。
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

PRIORITY_FLAG = "RSS_LOOP_PRIORITY"
DEFER_FLAG = "GEO_RESCUE_DEFER"
#: 繰り越し (= 前の run で選ばれなかった回数) がこれ以上なら「待ちすぎ」。1 run 1 時間で約 3h の上限
AGED_CARRIED_RUNS = 2
PURGE_AFTER_DAYS = 14

Mode = Literal["off", "shadow"]


def _to_mode(raw: str) -> Mode:
    # 1 / on も shadow に倒す (適用は未実装 — 配信の順は変えない)
    return "shadow" if raw.strip().lower() in {"shadow", "1", "on"} else "off"


def priority_mode() -> Mode:
    return _to_mode(os.environ.get(PRIORITY_FLAG, "0"))


def defer_mode() -> Mode:
    return _to_mode(os.environ.get(DEFER_FLAG, "0"))


def url_key(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Candidate:
    article_id: str
    importance_rank: int
    is_analysis_only: bool
    carried: int
    published: datetime | None


@dataclass(frozen=True)
class OrderComparison:
    old_selected: tuple[str, ...]
    new_selected: tuple[str, ...]
    only_old: tuple[str, ...]
    only_new: tuple[str, ...]
    aged_total: int
    aged_in_old: int
    aged_in_new: int


_FAR_FUTURE = datetime(9999, 1, 1, tzinfo=UTC)


def _published(c: Candidate) -> datetime:
    if c.published is None:
        return _FAR_FUTURE
    return c.published if c.published.tzinfo else c.published.replace(tzinfo=UTC)


def _new_key(c: Candidate) -> tuple[int, bool, bool, datetime]:
    return (
        c.importance_rank,
        c.is_analysis_only,
        c.carried < AGED_CARRIED_RUNS,
        _published(c),
    )


def compare_orders(candidates: list[Candidate], max_keep: int) -> OrderComparison:
    """実際の並び (入力順を保つ安定ソート) と新しい並びで max_keep 件を選んだ集合を比べる。"""
    old = sorted(candidates, key=lambda c: (c.importance_rank, c.is_analysis_only))[:max_keep]
    new = sorted(candidates, key=_new_key)[:max_keep]
    old_ids = tuple(c.article_id for c in old)
    new_ids = tuple(c.article_id for c in new)
    aged = {c.article_id for c in candidates if c.carried >= AGED_CARRIED_RUNS}
    return OrderComparison(
        old_selected=old_ids,
        new_selected=new_ids,
        only_old=tuple(i for i in old_ids if i not in set(new_ids)),
        only_new=tuple(i for i in new_ids if i not in set(old_ids)),
        aged_total=len(aged),
        aged_in_old=len(aged & set(old_ids)),
        aged_in_new=len(aged & set(new_ids)),
    )


class CarryoverStore:
    """URL ごとの繰り越し回数 (失敗は握って 0 に倒す — 収集を止めない)。"""

    def __init__(self, repo: RunHistoryRepository, *, now: datetime | None = None) -> None:
        self._repo = repo
        self._now = now or datetime.now(UTC)

    def bump(self, urls: list[str]) -> dict[str, int]:
        """今回見た URL を数え、鍵 → 繰り越した回数 (初見は 0) を返す。"""
        stamp = self._now.isoformat()
        out: dict[str, int] = {}
        try:
            with self._repo._connect() as conn:  # noqa: SLF001
                for url in urls:
                    key = url_key(url)
                    row = conn.execute(
                        "SELECT seen_count FROM rss_carryover WHERE url_key = ?", (key,)
                    ).fetchone()
                    seen = (int(row["seen_count"]) if row else 0) + 1
                    conn.execute(
                        "INSERT INTO rss_carryover (url_key, seen_count, first_seen_at,"
                        " last_seen_at) VALUES (?, ?, ?, ?) ON CONFLICT(url_key) DO UPDATE SET"
                        " seen_count = excluded.seen_count, last_seen_at = excluded.last_seen_at",
                        (key, seen, stamp, stamp),
                    )
                    out[key] = seen - 1
        except Exception as e:  # noqa: BLE001
            _log.warning("rss_carryover_failed", error_type=type(e).__name__)
            return {url_key(u): 0 for u in urls}
        return out

    def purge(self) -> None:
        cutoff = (self._now - timedelta(days=PURGE_AFTER_DAYS)).isoformat()
        try:
            with self._repo._connect() as conn:  # noqa: SLF001
                conn.execute("DELETE FROM rss_carryover WHERE last_seen_at < ?", (cutoff,))
        except Exception as e:  # noqa: BLE001
            _log.warning("rss_carryover_purge_failed", error_type=type(e).__name__)


def log_priority_shadow(
    candidates: list[Candidate], max_keep: int, *, store: CarryoverStore | None = None
) -> None:
    """``rss_loop_priority_shadow`` を出す (記事 id の集合は件数だけ。本文・URL は出さない)。"""
    if store is not None:
        store.purge()
    cmp = compare_orders(candidates, max_keep)
    _log.info(
        "rss_loop_priority_shadow",
        candidates=len(candidates),
        max_keep=max_keep,
        overlap=len(cmp.old_selected) - len(cmp.only_old),
        only_old=len(cmp.only_old),
        only_new=len(cmp.only_new),
        aged_total=cmp.aged_total,
        aged_in_old=cmp.aged_in_old,
        aged_in_new=cmp.aged_in_new,
    )


def log_defer_shadow(
    *, rescue_seconds: float, rescued: int, rescued_in_kept: int, kept: int
) -> None:
    """救済を後段へ回したときに空く時間と枠の見積り。"""
    _log.info(
        "geo_rescue_defer_shadow",
        rescue_seconds=round(rescue_seconds, 1),
        rescued=rescued,
        rescued_in_kept=rescued_in_kept,
        kept=kept,
    )
