"""AN-05 利用側切替の影の比較スクリプト (直近 14 日の旧集合 vs 新集合)。

使い方:
  docker exec -w /app kuebiko python scripts/importance_tier_diff.py --consumer digest
  docker exec -w /app kuebiko python scripts/importance_tier_diff.py --consumer all --days 14

追加される id と見出し (最大 50 件) および削除件数を出力する。削除が 1 件でもあれば終了コード 1。
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.storage.db_backend import connect as backend_connect
from src.storage.db_backend import is_pg_enabled

_CONSUMERS = ("digest", "focus", "solo", "search", "map", "public")


def _fetch_map(con: Any, sql: str, params: tuple[Any, ...]) -> dict[str, str]:
    rows = con.execute(sql, params).fetchall()
    return {str(r[0]): str(r[1] or "") for r in rows}


def diff_consumer(
    con: Any, consumer: str, *, days: int = 14
) -> tuple[dict[str, str], dict[str, str]]:
    """指定 ``consumer`` の直近 ``days`` 日における ``(旧 {id: title}, 新 {id: title})`` を返す。"""
    since = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    eff = "COALESCE(importance_tier, importance)"
    if consumer == "digest":
        # high_threat_digest + db_filter (high 昇格対象)
        old = _fetch_map(
            con,
            "SELECT DISTINCT article_id, title FROM articles"
            " WHERE status='posted' AND duplicate_of IS NULL AND analysis_only IS NULL"
            " AND importance='high' AND created_at >= ?",
            (since,),
        )
        new = _fetch_map(
            con,
            f"SELECT DISTINCT article_id, title FROM articles"  # noqa: S608
            f" WHERE status='posted' AND duplicate_of IS NULL AND analysis_only IS NULL"
            f" AND {eff}='high' AND created_at >= ?",
            (since,),
        )
        return old, new

    if consumer == "focus":
        # PIR Daily Focus (pir entity 付き記事で high となるもの)
        old = _fetch_map(
            con,
            "SELECT DISTINCT a.article_id, a.title FROM articles a"
            " JOIN article_entities e ON e.article_id = a.article_id"
            " WHERE e.entity_type='pir' AND a.status='posted' AND a.analysis_only IS NULL"
            " AND a.importance='high' AND a.created_at >= ?",
            (since,),
        )
        new = _fetch_map(
            con,
            "SELECT DISTINCT a.article_id, a.title FROM articles a"  # noqa: S608
            " JOIN article_entities e ON e.article_id = a.article_id"
            " WHERE e.entity_type='pir' AND a.status='posted' AND a.analysis_only IS NULL"
            " AND COALESCE(a.importance_tier, a.importance)='high' AND a.created_at >= ?",
            (since,),
        )
        return old, new

    if consumer == "solo":
        # 単独記事イベントで生成対象 (high または best_level=1)
        old = _fetch_map(
            con,
            "SELECT i.id, COALESCE(v.headline, i.id) FROM event_items i"
            " LEFT JOIN event_item_versions v ON v.item_id=i.id AND v.version=i.current_version"
            " WHERE i.merged_into IS NULL AND i.last_reported_at >= ?"
            " AND i.importance='high'",
            (since,),
        )
        new = _fetch_map(
            con,
            "SELECT i.id, COALESCE(v.headline, i.id) FROM event_items i"
            " LEFT JOIN event_item_versions v ON v.item_id=i.id AND v.version=i.current_version"
            " WHERE i.merged_into IS NULL AND i.last_reported_at >= ?"
            " AND (i.importance='high' OR i.best_level=1)",
            (since,),
        )
        return old, new

    if consumer == "public":
        # 公開面掲載対象 (current_version > 0 のうち high または best_level <= 1)
        old = _fetch_map(
            con,
            "SELECT i.id, COALESCE(v.headline, i.id) FROM event_items i"
            " JOIN event_item_versions v ON v.item_id=i.id AND v.version=i.current_version"
            " WHERE i.merged_into IS NULL AND i.current_version > 0 AND i.last_reported_at >= ?"
            " AND i.importance='high'",
            (since,),
        )
        new = _fetch_map(
            con,
            "SELECT i.id, COALESCE(v.headline, i.id) FROM event_items i"
            " JOIN event_item_versions v ON v.item_id=i.id AND v.version=i.current_version"
            " WHERE i.merged_into IS NULL AND i.current_version > 0 AND i.last_reported_at >= ?"
            " AND (i.importance='high' OR i.best_level <= 1)",
            (since,),
        )
        return old, new

    if consumer in ("search", "map"):
        # 検索 facet / 地図 high 絞り込み
        old = _fetch_map(
            con,
            "SELECT DISTINCT article_id, title FROM articles"
            " WHERE status='posted' AND importance='high' AND created_at >= ?",
            (since,),
        )
        new = _fetch_map(
            con,
            f"SELECT DISTINCT article_id, title FROM articles"  # noqa: S608
            f" WHERE status='posted' AND {eff}='high' AND created_at >= ?",
            (since,),
        )
        return old, new

    msg = f"Unknown consumer: {consumer}"
    raise ValueError(msg)


def main() -> int:
    parser = argparse.ArgumentParser(description="Diff old vs effective importance tier consumers")
    parser.add_argument("--consumer", required=True, choices=["all", *_CONSUMERS])
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--db", type=Path, default=Path("data/run_history.db"))
    args = parser.parse_args()

    targets = list(_CONSUMERS) if args.consumer == "all" else [args.consumer]
    any_removed = False
    with backend_connect(args.db) as con:
        if is_pg_enabled():
            con.execute("SET statement_timeout = '20s'")
        for name in targets:
            old, new = diff_consumer(con, name, days=args.days)
            added_ids = sorted(set(new) - set(old))
            removed_ids = sorted(set(old) - set(new))
            print(
                f"[{name}] days={args.days} old={len(old)} new={len(new)}"
                f" added={len(added_ids)} removed={len(removed_ids)}"
            )
            if removed_ids:
                any_removed = True
                print("  REMOVED (BUG — tier must never lower triage):")
                for rid in removed_ids[: args.limit]:
                    print(f"    - {rid}\t{old[rid][:100]}")
            for aid in added_ids[: args.limit]:
                print(f"    + {aid}\t{new[aid][:100]}")
            if len(added_ids) > args.limit:
                print(f"    ... (+{len(added_ids) - args.limit} more)")
    return 1 if any_removed else 0


if __name__ == "__main__":
    sys.exit(main())
