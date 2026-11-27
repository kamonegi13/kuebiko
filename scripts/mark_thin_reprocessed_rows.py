#!/usr/bin/env python3
"""薄い本文から要約を作られた extract_failed の行に「分析から除外」の印を付ける (2026-11-28)。

11-19 監査 D2 P0-3a。再取得の経路が、取り直した本文に関門を当てずに要約していた
(REPROCESS_BODY_GATE の前)。status='extract_failed'・要約あり・本文 600 字未満の行が、
11-05〜11-19 の作成分で 82 行ある (利用者判断 11-28: 消さず、戻せる形で除外の印を付ける)。

印 = ``failure_reason`` を ``excluded: thin_reprocess`` で始まる値にする。``analysis_only`` は
使わない — あちらは「配信せず分析に**残す**」行の印 (status='posted' と組) で、意味が逆。
``failure_reason LIKE 'degenerate_body:%'`` を条件にする late_body の昇格・thin_body の回収
からもこの印で外れる (薄い本文なので昇格すべき行ではない)。要約・entity・本文は消さない。

使い方 (本番の DB を読む。コンテナの中で):
    docker compose run --rm --no-deps -T kuebiko python scripts/mark_thin_reprocessed_rows.py
    ... --apply   # 退避表 _backup_thin_reprocess_<日付> を作ってから更新する
既定は dry-run (件数と日別の内訳だけ出す)。既定の期間 (11-05〜11-20 未満) は 82 行を再現する。
期間を広げる (``--since 2000-01-01 --until 2100-01-01``) と全期間の同型の行も対象になる。

戻し方 (退避表の元の failure_reason へ):
    UPDATE articles a SET failure_reason = b.failure_reason
      FROM _backup_thin_reprocess_<日付> b
     WHERE a.id = b.id AND a.failure_reason LIKE 'excluded: thin_reprocess%';
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.storage.run_history import RunHistoryRepository  # noqa: E402

EXCLUDED_REASON = "excluded: thin_reprocess"
DEFAULT_SINCE = "2026-11-05"
DEFAULT_UNTIL = "2026-11-20"
THIN_BODY_MAX_CHARS = 600  # 取り込みの薄い本文の関門と同じ線
# LIKE の型はパラメータで渡す (SQL に % を直書きすると PG の psycopg が placeholder と読む)
DEGENERATE_LIKE = "degenerate_body:%"
_SELECT = (
    "SELECT id, article_id, created_at, failure_reason FROM articles"
    " WHERE status = 'extract_failed' AND failure_reason LIKE ?"
    " AND COALESCE(summary, '') <> ''"
    " AND LENGTH(COALESCE(body, '')) < ?"
    " AND datetime(created_at) >= datetime(?) AND datetime(created_at) < datetime(?)"
    " ORDER BY id"
)


def select_targets(conn: Any, since: str, until: str) -> list[dict[str, Any]]:
    """印を付ける対象の行 (id・article_id・created_at・元の failure_reason)。"""
    rows = conn.execute(_SELECT, (DEGENERATE_LIKE, THIN_BODY_MAX_CHARS, since, until)).fetchall()
    return [dict(r) for r in rows]


def apply_mark(repo: RunHistoryRepository, ids: list[int], stamp: str) -> tuple[str, int]:
    """退避表を作ってから印を付ける。戻り値 = (退避表名, 更新行数)。"""
    backup = f"_backup_thin_reprocess_{stamp}"
    marks = ",".join("?" for _ in ids)
    with repo.atomic(), repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            f"CREATE TABLE {backup} AS SELECT id, article_id, failure_reason"  # noqa: S608
            f" FROM articles WHERE id IN ({marks})",
            tuple(ids),
        )
        cur = conn.execute(
            "UPDATE articles SET failure_reason = ?"  # noqa: S608
            f" WHERE id IN ({marks}) AND status = 'extract_failed'"
            " AND failure_reason LIKE ?",
            (EXCLUDED_REASON, *ids, DEGENERATE_LIKE),
        )
    return backup, int(cur.rowcount)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--since", default=DEFAULT_SINCE)
    ap.add_argument("--until", default=DEFAULT_UNTIL)
    ap.add_argument("--apply", action="store_true", help="退避してから更新する (既定 dry-run)")
    args = ap.parse_args()
    repo = RunHistoryRepository()
    with repo._connect() as conn:  # noqa: SLF001
        targets = select_targets(conn, args.since, args.until)
    by_day = Counter(str(t["created_at"])[:10] for t in targets)
    print(f"対象: {len(targets)} 行 ({args.since} 以上 {args.until} 未満)")
    for day, n in sorted(by_day.items()):
        print(f"  {day} {n:3d}")
    if not args.apply or not targets:
        return 0
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    backup, updated = apply_mark(repo, [int(t["id"]) for t in targets], stamp)
    print(f"更新: {updated} 行 (退避表 {backup})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
