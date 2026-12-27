#!/usr/bin/env python3
"""CT-15: 同じ語のくり返しを含む body_ja を検出し、退避したうえで消して再翻訳の列に戻す。

既定は dry-run (読み取りのみ)。``--apply`` を付けたときだけ退避表 ``_backup_body_ja_ct15`` を
作り、``clear_article_body_ja`` と ``clear_body_ja_chunks`` で訳を消す。

使い方:
    python scripts/retro_body_ja_loop.py
    python scripts/retro_body_ja_loop.py --ids 101 102 --apply
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline.summary_runaway import has_char_loop  # noqa: E402
from src.storage.run_history import RunHistoryRepository  # noqa: E402

BACKUP_TABLE = "_backup_body_ja_ct15"


@dataclass(frozen=True)
class LoopedRow:
    row_id: int
    article_id: str
    body_ja_len: int


def find_looped_rows(
    repo: RunHistoryRepository,
    *,
    only_ids: Sequence[int] | None = None,
) -> list[LoopedRow]:
    """``has_char_loop(body_ja) and not has_char_loop(body)`` な行を id 昇順で返す。"""
    filter_ids = set(only_ids) if only_ids else None
    found: list[LoopedRow] = []
    with repo._connect() as con:
        rows = con.execute(
            "SELECT id, article_id, body, body_ja FROM articles "
            "WHERE body_ja IS NOT NULL AND body_ja <> '' ORDER BY id"
        ).fetchall()
    for row in rows:
        row_id = int(row["id"])
        if filter_ids is not None and row_id not in filter_ids:
            continue
        body_ja = str(row["body_ja"] or "")
        body = str(row["body"] or "")
        if has_char_loop(body_ja) and not has_char_loop(body):
            found.append(
                LoopedRow(
                    row_id=row_id,
                    article_id=str(row["article_id"]),
                    body_ja_len=len(body_ja),
                )
            )
    return found


def run(
    repo: RunHistoryRepository,
    *,
    only_ids: Sequence[int] | None = None,
    apply: bool = False,
) -> list[LoopedRow]:
    targets = find_looped_rows(repo, only_ids=only_ids)
    if not apply or not targets:
        return targets
    ids = [t.row_id for t in targets]
    placeholders = ",".join("?" for _ in ids)
    with repo._connect() as con:
        con.execute(
            f"CREATE TABLE {BACKUP_TABLE} AS "
            f"SELECT id, body_ja FROM articles WHERE id IN ({placeholders})",
            ids,
        )
    seen_aids: set[str] = set()
    for t in targets:
        if t.article_id in seen_aids:
            continue
        seen_aids.add(t.article_id)
        repo.clear_article_body_ja(t.article_id)
        repo.clear_body_ja_chunks(t.article_id)
    return targets


def _parse_ids(raw: Sequence[str] | None) -> list[int] | None:
    if not raw:
        return None
    out: list[int] = []
    for item in raw:
        for part in item.split(","):
            s = part.strip()
            if s:
                out.append(int(s))
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ids", nargs="*", help="対象の articles.id (スペースまたはカンマ区切り)")
    parser.add_argument("--apply", action="store_true", help="退避表を作って訳を消す")
    args = parser.parse_args(argv)
    only_ids = _parse_ids(args.ids)
    repo = RunHistoryRepository()
    targets = run(repo, only_ids=only_ids, apply=args.apply)
    mode = "APPLIED" if args.apply else "DRY-RUN"
    print(f"[{mode}] looped body_ja rows: {len(targets)}")
    for t in targets:
        print(f"  id={t.row_id} article_id={t.article_id} body_ja_chars={t.body_ja_len}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
