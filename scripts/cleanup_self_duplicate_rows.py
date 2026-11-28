#!/usr/bin/env python3
"""duplicate_of が自分自身の article_id になっている行を片づける (2026-11-28 監査 P0-2)。

同じ Grok レポートが同じ投稿を 2 回含むと同じ article_id が 1 run で 2 行書かれ、2 行目が
``duplicate_of = article_id`` (配信なし) になっていた。修正は ``unique_by_subarticle_id`` ほか。
既存行の扱い:
  - 同じ article_id の別行がある -> 自己参照の行を削除 (退避表に写してから)
  - 別行がない -> duplicate_of を NULL にする (行は残す)

使い方 (コンテナの中で):
    docker compose run --rm --no-deps -T kuebiko python scripts/cleanup_self_duplicate_rows.py
    ... --apply   # 退避表 _backup_self_duplicate_<日付> を作ってから変更する
既定は dry-run (件数だけ出す)。
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.storage.run_history import RunHistoryRepository  # noqa: E402

SELF_ROWS_SQL = (
    "SELECT a.id, a.article_id,"
    " EXISTS (SELECT 1 FROM articles b WHERE b.article_id = a.article_id AND b.id <> a.id)"
    " AS has_sibling"
    " FROM articles a WHERE a.duplicate_of = a.article_id"
)


def plan(repo: RunHistoryRepository) -> tuple[list[int], list[int]]:
    """(削除する行 id, duplicate_of を NULL にする行 id)。"""
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(SELF_ROWS_SQL).fetchall()
    delete_ids = [int(r["id"]) for r in rows if r["has_sibling"]]
    null_ids = [int(r["id"]) for r in rows if not r["has_sibling"]]
    return delete_ids, null_ids


def apply(
    repo: RunHistoryRepository, delete_ids: list[int], null_ids: list[int], stamp: str
) -> str:
    backup = f"_backup_self_duplicate_{stamp}"
    all_ids = [*delete_ids, *null_ids]
    marks = ",".join("?" for _ in all_ids)
    with repo.atomic(), repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            f"CREATE TABLE {backup} AS SELECT * FROM articles WHERE id IN ({marks})",  # noqa: S608
            tuple(all_ids),
        )
        if delete_ids:
            dm = ",".join("?" for _ in delete_ids)
            conn.execute(f"DELETE FROM articles WHERE id IN ({dm})", tuple(delete_ids))  # noqa: S608
        if null_ids:
            nm = ",".join("?" for _ in null_ids)
            conn.execute(
                f"UPDATE articles SET duplicate_of = NULL WHERE id IN ({nm})",  # noqa: S608
                tuple(null_ids),
            )
    return backup


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="退避してから変更する (既定 dry-run)")
    args = ap.parse_args()
    repo = RunHistoryRepository()
    delete_ids, null_ids = plan(repo)
    print(f"自己参照の行: 削除 {len(delete_ids)} 行 / duplicate_of を NULL に {len(null_ids)} 行")
    if not args.apply or not (delete_ids or null_ids):
        return 0
    backup = apply(repo, delete_ids, null_ids, datetime.now(UTC).strftime("%Y%m%d"))
    print(f"完了 (退避表 {backup})。戻し: INSERT INTO articles SELECT * FROM {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
