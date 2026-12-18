"""Phase 6 (過去参照): time-machine 振り返り。

「あの週、何が起きていたか」を既存データ (synthesis 履歴 + 記事 + actor 活動 +
Phase 4 forecast の的中結果) から再構成する。Phase 5/6 の蓄積を待たずに、既に貯まった
週次 synthesis と記事で今すぐ価値が出る。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from src.storage.run_history import RunHistoryRepository
from src.synthesis.truncation import truncation_fields

_JST = ZoneInfo("Asia/Tokyo")
_MAX_TOP_ARTICLES = 25
_MAX_TOP_ACTORS = 12


def _week_window(weeks_ago: int, now: datetime) -> tuple[datetime, datetime, str]:
    """``weeks_ago`` 週前の JST 月曜 00:00 を起点とする 1 週間 window を返す。"""
    base = now.astimezone(_JST)
    this_monday = base.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
        days=base.weekday()
    )
    target = this_monday - timedelta(weeks=weeks_ago)
    start = target.astimezone(UTC)
    end = (target + timedelta(days=7)).astimezone(UTC)
    label = f"{target:%Y-%m-%d} 〜 {(target + timedelta(days=6)):%Y-%m-%d} JST"
    return start, end, label


def build_retrospect(
    repo: RunHistoryRepository,
    *,
    weeks_ago: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    """指定週の振り返りスナップショットを組み立てる (read-only)。"""
    now = now or datetime.now(UTC)
    start, end, label = _week_window(weeks_ago, now)

    # 1. その週の weekly synthesis (period_start が window 内)
    synthesis: dict[str, Any] | None = None
    for rec in repo.list_synthesis(period_type="weekly", limit=26):
        if start <= rec.period_start < end:
            synthesis = {
                "headline": rec.headline,
                "weight_section": rec.weight_section,
                "chain_section": rec.chain_section,
                "cog_section": rec.cog_section,
                "spillover_section": rec.spillover_section,
                "pir_section": rec.pir_section,
                "article_count": rec.article_count,
                "generated_at": rec.generated_at.isoformat(),
                **truncation_fields(rec),
            }
            break

    # 2. その週の主要記事 (high/medium、新しい順)
    arts = repo.list_articles(
        importance_in=["high", "medium"],
        status="posted",
        since=start,
        until=end,
        limit=_MAX_TOP_ARTICLES,
    )
    top_articles = [
        {
            "article_id": a.article_id,
            "title": a.title,
            "url": a.url,
            "importance": a.importance,
            "category": a.category,
            "socio_political_intent": a.socio_political_intent,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in arts
    ]

    # 3. その週に活動した actor (出現件数 top)
    actor_times = repo.entity_event_times("actor", since=start)
    actor_counts: list[tuple[str, int]] = []
    for value, times in actor_times.items():
        n = sum(1 for t in times if start <= t < end)
        if n > 0:
            actor_counts.append((value, n))
    actor_counts.sort(key=lambda kv: kv[1], reverse=True)
    top_actors = [{"value": v, "count": n} for v, n in actor_counts[:_MAX_TOP_ACTORS]]

    # 5. その週の weekly recap 本文 (段5: 永続化した F1 deep dive narrative)
    recap = repo.get_weekly_recap_in_window(start=start, end=end)

    return {
        "weeks_ago": weeks_ago,
        "period": {"start": start.isoformat(), "end": end.isoformat(), "label": label},
        "synthesis": synthesis,
        "recap": recap,
        "top_articles": top_articles,
        "top_actors": top_actors,
        "has_data": bool(synthesis or recap or top_articles or top_actors),
    }


def _fired_indicators(start: datetime, until: datetime) -> list[dict[str, str]]:
    """24h に発火した情勢の兆候 (失敗しても閲覧を止めない)。"""
    try:
        from src.assessment.situation_store import SituationStore

        return SituationStore().fired_indicators_between(
            start.astimezone(UTC).isoformat(), until.astimezone(UTC).isoformat()
        )
    except Exception:  # noqa: BLE001 — 補足の表示で日次ブリーフの閲覧を壊さない
        return []


def build_brief_context(
    repo: RunHistoryRepository,
    *,
    until: datetime,
) -> dict[str, Any]:
    """ブリーフ閲覧時の補足コンテキスト (時間軸統合 P2/P3、read-only)。

    日次ブリーフの本文 (配信物 = 不変の記録) には焼き込まず、閲覧時に計算する —
    振り返り (週次) と同じ「本文 + 活動アクター」の文法を日次にも与える。

    - top_actors: ``until`` 直前 24h に活動した actor (週次集計と同じクエリの窓替え)
    - fired_indicators: 同じ 24h に発火した情勢の兆候 (台帳の I&W、情勢の題つき)。
      「何が見えれば答えが変わるか」の答え合わせを、読む流れの中で見せる
    """
    start = until - timedelta(hours=24)
    actor_times = repo.entity_event_times("actor", since=start)
    actor_counts: list[tuple[str, int]] = []
    for value, times in actor_times.items():
        n = sum(1 for t in times if start <= t < until)
        if n > 0:
            actor_counts.append((value, n))
    actor_counts.sort(key=lambda kv: kv[1], reverse=True)
    top_actors = [{"value": v, "count": n} for v, n in actor_counts[:_MAX_TOP_ACTORS]]

    fired_indicators = _fired_indicators(start, until)

    jst_start = start.astimezone(_JST)
    jst_until = until.astimezone(_JST)
    return {
        "window_label": f"{jst_start:%m/%d %H:%M} 〜 {jst_until:%m/%d %H:%M} JST",
        "top_actors": top_actors,
        "fired_indicators": fired_indicators,
    }
