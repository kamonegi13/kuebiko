#!/usr/bin/env python3
"""不変 KB スナップショット & 凍結アーカイブ生成 CLI (KB-1-05 / H-E)。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.kb.snapshot import DEFAULT_SNAPSHOT_DIR, create_kb_snapshot  # noqa: E402
from src.storage.db_backend import connect  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="KB 不変スナップショット生成 CLI")
    p.add_argument("--snapshot-dir", type=Path, default=DEFAULT_SNAPSHOT_DIR)
    p.add_argument("--no-archive", action="store_true", help="DB 記録のみ (凍結ファイル未生成)")
    p.add_argument("--apply", action="store_true", help="スナップショットを確定保存")
    args = p.parse_args(argv)

    if not args.apply:
        print("[dry-run] Pass --apply to record kb_snapshots and create frozen archive.")
        return 0
    con = connect()
    res = create_kb_snapshot(
        con,
        snapshot_dir=args.snapshot_dir,
        write_archive=not args.no_archive,
    )
    print(
        json.dumps(
            {
                "snapshot_id": res.snapshot_id,
                "combined_sha256": res.combined_sha256,
                "archive_path": res.archive_path,
                "sources": res.sources,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
