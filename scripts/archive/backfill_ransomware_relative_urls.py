#!/usr/bin/env python3
"""ransomware.live の記事の相対 URL (``/post/…`` 等) を絶対 URL にする (2026-11-28 監査 P1-3)。

取り込み (`sources/ransomware_live.absolutize_url`) は修正済み。既存の相対 URL の行
(97 行、06-18〜11-18) だけを、公開面のリンク切れ防止のため遡及する。

使い方 (コンテナの中で):
    docker compose run --rm --no-deps -T kuebiko python scripts/backfill_ransomware_relative_urls.py
    ... --apply   # 退避表 _backup_rl_relative_url_<日付> を作ってから更新する
既定は dry-run (件数だけ出す)。
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.sources.ransomware_live import absolutize_url  # noqa: E402
from src.storage.run_history import RunHistoryRepository  # noqa: E402

SELECT_SQL = (
    "SELECT id, url FROM articles WHERE LOWER(feed_title) = 'ransomware.live' AND url LIKE '/%'"
)


def plan(repo: RunHistoryRepository) -> list[tuple[int, str]]:
    """(行 id, 新しい URL)。絶対化できない (空になる) 行は含めない。"""
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(SELECT_SQL).fetchall()
    fixed = [(int(r["id"]), absolutize_url(str(r["url"]))) for r in rows]
    return [(i, u) for i, u in fixed if u]


def apply(repo: RunHistoryRepository, changes: list[tuple[int, str]], stamp: str) -> str:
    backup = f"_backup_rl_relative_url_{stamp}"
    marks = ",".join("?" for _ in changes)
    with repo.atomic(), repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            f"CREATE TABLE {backup} AS SELECT id, article_id, url FROM articles"  # noqa: S608
            f" WHERE id IN ({marks})",
            tuple(i for i, _ in changes),
        )
        for row_id, url in changes:
            conn.execute("UPDATE articles SET url = ? WHERE id = ?", (url, row_id))
    return backup


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="退避してから更新する (既定 dry-run)")
    args = ap.parse_args()
    repo = RunHistoryRepository()
    changes = plan(repo)
    print(f"相対 URL の行: {len(changes)} 行")
    if not args.apply or not changes:
        return 0
    backup = apply(repo, changes, datetime.now(UTC).strftime("%Y%m%d"))
    print(
        f"更新完了 (退避表 {backup})。戻し: "
        f"UPDATE articles SET url=b.url FROM {backup} b WHERE articles.id=b.id"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
