"""RSS 公平枠の「未見プール」の内訳 (記録専用の純関数、2026-11-06)。

未見が処理量を超え続ける飽和の対処 (feed へ厚く配る / max_articles を上げる) を
決める材料として、年齢別・feed 別の未見の内訳を 1 行のログにする。選抜の結果は変えない。
出すのは feed 名・件数・年齢だけ (記事本文・URL は出さない、CLAUDE.md §4)。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from src.tools.article_model import Article

# 年齢の帯の上限 (公開日基準)。(ラベル, 上限)。最後の帯の上限は無し
AGE_BUCKETS: tuple[tuple[str, timedelta | None], ...] = (
    ("lt_6h", timedelta(hours=6)),
    ("6_24h", timedelta(hours=24)),
    ("1_3d", timedelta(days=3)),
    ("3_7d", timedelta(days=7)),
    ("gt_7d", None),
)
UNKNOWN_AGE_BUCKET = "unknown"
TOP_FEEDS_LIMIT = 10
_SECONDS_PER_HOUR = 3600.0


@dataclass(frozen=True)
class FeedUnseenEntry:
    feed: str
    unseen: int
    oldest_age_hours: float | None


@dataclass(frozen=True)
class UnseenBreakdown:
    unseen_by_age: Mapping[str, int]
    selected_by_age: Mapping[str, int]
    top_feeds: tuple[FeedUnseenEntry, ...]
    feeds_at_per_feed_limit: int


def _aware(published: datetime) -> datetime:
    return published if published.tzinfo else published.replace(tzinfo=UTC)


def _age_bucket(article: Article, now: datetime) -> str:
    if article.published is None:
        return UNKNOWN_AGE_BUCKET
    age = now - _aware(article.published)
    for label, upper in AGE_BUCKETS:
        if upper is None or age < upper:
            return label
    return AGE_BUCKETS[-1][0]  # pragma: no cover


def _histogram(articles: Sequence[Article], now: datetime) -> dict[str, int]:
    counts = {label: 0 for label, _ in AGE_BUCKETS}
    counts[UNKNOWN_AGE_BUCKET] = 0
    for a in articles:
        counts[_age_bucket(a, now)] += 1
    return counts


def _oldest_age_hours(articles: Sequence[Article], now: datetime) -> float | None:
    dated = [_aware(a.published) for a in articles if a.published is not None]
    if not dated:
        return None
    return round((now - min(dated)).total_seconds() / _SECONDS_PER_HOUR, 1)


def compute_unseen_breakdown(
    unseen_by_feed: Mapping[str, Sequence[Article]],
    selected: Sequence[Article],
    *,
    per_feed_limit: int,
    now: datetime,
    top_n: int = TOP_FEEDS_LIMIT,
) -> UnseenBreakdown:
    """選抜前の feed 別未見と選ばれた記事から内訳を作る (入力は変更しない)。"""
    all_unseen = [a for lst in unseen_by_feed.values() for a in lst]
    ranked = sorted(unseen_by_feed.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:top_n]
    return UnseenBreakdown(
        unseen_by_age=_histogram(all_unseen, now),
        selected_by_age=_histogram(selected, now),
        top_feeds=tuple(
            FeedUnseenEntry(name, len(lst), _oldest_age_hours(lst, now)) for name, lst in ranked
        ),
        feeds_at_per_feed_limit=sum(
            1 for lst in unseen_by_feed.values() if len(lst) >= per_feed_limit
        ),
    )
