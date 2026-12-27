"""M9 母集団切替の前後比較スクリプト (DA-15 / M9 束 A〜E)。

直近 14 日 (既定) の旧クエリと新 ``population()`` クエリの件数・差分記事 id (先頭 20 件)
を比較して出力する。読み取り専用。
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.storage.article_population import population
from src.storage.db_backend import connect as backend_connect
from src.storage.db_backend import is_pg_enabled
from src.storage.event_time import event_ts_dt_sql

_OLD_POSTED = (
    "status='posted' AND datetime(created_at) >= datetime(?) AND datetime(created_at) < datetime(?)"
)
_NEW_EVENT: dict[str, Any] = {
    "anchor": "event",
    "exclude_duplicates": True,
    "exclude_analysis_only": True,
}

_TARGETS: dict[str, dict[str, Any]] = {
    # 束 A: overview.py
    "overview._grouped_counts": {"old_where": _OLD_POSTED, "new_kwargs": _NEW_EVENT},
    "overview._japan_targeted_count": {
        "old_where": (
            f"{_OLD_POSTED} AND analysis_only IS NULL AND importance IN ('high','medium')"
        ),
        "new_kwargs": _NEW_EVENT,
        "extra_where": "importance IN ('high','medium')",
    },
    "overview._actionable_count": {
        "old_where": f"{_OLD_POSTED} AND analysis_only IS NULL",
        "new_kwargs": _NEW_EVENT,
    },
    "overview._source_confidence": {"old_where": _OLD_POSTED, "new_kwargs": _NEW_EVENT},
    "overview._actor_nation_counts": {
        "old_where": f"{_OLD_POSTED} AND subject_actor_ids IS NOT NULL",
        "new_kwargs": _NEW_EVENT,
        "extra_where": "subject_actor_ids IS NOT NULL",
    },
    "overview._adversary_actors_in_window": {
        "old_where": _OLD_POSTED,
        "new_kwargs": {**_NEW_EVENT, "one_row_per_article": False},
    },
    # 束 B: tools / trend_aggregator / aggregate_signal
    "assistant._article_stats": {"old_where": _OLD_POSTED, "new_kwargs": _NEW_EVENT},
    "trend_aggregator._fetch_articles": {"old_where": _OLD_POSTED, "new_kwargs": _NEW_EVENT},
    "aggregate_signal._fetch_axis_candidates": {
        "old_where": _OLD_POSTED,
        "new_kwargs": _NEW_EVENT,
    },
    # 束 C: standing_posture / standing_proximity (重複は除外しない)
    "standing_posture._window_counts": {
        "old_where": _OLD_POSTED,
        "new_sql": (
            f"SELECT DISTINCT article_id FROM articles WHERE status='posted'"
            f" AND {event_ts_dt_sql('')} >= datetime(?) AND {event_ts_dt_sql('')} < datetime(?)"
        ),
    },
    # 束 D: articles_for_entity_keys / list_subject_article_rows
    "repo_articles.articles_for_entity_keys": {
        "old_where": _OLD_POSTED,
        "new_kwargs": {
            "anchor": "event",
            "exclude_duplicates": True,
            "exclude_analysis_only": False,
            "one_row_per_article": False,
        },
    },
    # 束 E: synthesis/generator.py
    "synthesis._build_high_importance_cross_axis": {
        "old_where": _OLD_POSTED,
        "new_kwargs": {
            "anchor": "ingest",
            "exclude_duplicates": False,
            "exclude_analysis_only": False,
            "one_row_per_article": True,
        },
    },
}


def compare_target(con: Any, name: str, *, days: int = 14) -> dict[str, Any]:
    """指定関数の旧・新母集団 (直近 ``days`` 日) を比較する。"""
    spec = _TARGETS[name]
    until = datetime.now(UTC)
    since = until - timedelta(days=days)
    old_sql = f"SELECT article_id FROM articles WHERE {spec['old_where']}"  # noqa: S608
    old_rows = con.execute(old_sql, (since.isoformat(), until.isoformat())).fetchall()
    old_ids = [str(r["article_id"]) for r in old_rows]

    if "new_sql" in spec:
        new_rows = con.execute(spec["new_sql"], (since.isoformat(), until.isoformat())).fetchall()
    else:
        pop = population(since=since, until=until, **spec["new_kwargs"])
        extra = f" AND {spec['extra_where']}" if spec.get("extra_where") else ""
        new_sql = f"SELECT article_id FROM articles WHERE {pop.where}{extra}"  # noqa: S608
        new_rows = con.execute(new_sql, pop.params).fetchall()
    new_ids = [str(r["article_id"]) for r in new_rows]

    old_set, new_set = set(old_ids), set(new_ids)
    removed = sorted(old_set - new_set)
    added = sorted(new_set - old_set)
    return {
        "target": name,
        "days": days,
        "old_rows": len(old_ids),
        "new_rows": len(new_ids),
        "old_distinct": len(old_set),
        "new_distinct": len(new_set),
        "removed_count": len(removed),
        "added_count": len(added),
        "removed_sample": removed[:20],
        "added_sample": added[:20],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare old vs M9 article population")
    parser.add_argument(
        "target",
        choices=["all", *sorted(_TARGETS)],
        help="Target function name (or 'all')",
    )
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--db", type=Path, default=Path("data/run_history.db"))
    args = parser.parse_args()

    targets = sorted(_TARGETS) if args.target == "all" else [args.target]
    with backend_connect(args.db) as con:
        if is_pg_enabled():
            con.execute("SET statement_timeout = '20s'")
        for name in targets:
            res = compare_target(con, name, days=args.days)
            print(
                f"{res['target']}: old_rows={res['old_rows']} (distinct={res['old_distinct']})"
                f" -> new_rows={res['new_rows']} (distinct={res['new_distinct']})"
                f" | removed={res['removed_count']} added={res['added_count']}"
            )
            if res["removed_sample"]:
                print(f"  removed[:20]: {', '.join(res['removed_sample'])}")
            if res["added_sample"]:
                print(f"  added[:20]: {', '.join(res['added_sample'])}")


if __name__ == "__main__":
    main()
