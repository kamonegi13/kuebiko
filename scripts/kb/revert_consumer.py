#!/usr/bin/env python3
"""KB 補完列の楽観ロック巻き戻し CLI (KB-1-05 / C5・H-E)。

使い方:
    uv run python scripts/kb/revert_consumer.py \\
        --consumer victim_country --since 2026-12-29T00:00:00Z
    uv run python scripts/kb/revert_consumer.py \\
        --consumer victim_country --since 2026-12-29T00:00:00Z --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.kb.provenance import revert_consumer_rows  # noqa: E402
from src.storage.db_backend import connect  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="KB 消費者書き込みの楽観ロック巻き戻し CLI")
    p.add_argument("--consumer", required=True, choices=["victim_country", "victim_sector"])
    p.add_argument("--since", required=True, help="対象開始時刻 ISO-8601 UTC")
    p.add_argument(
        "--apply", action="store_true", help="実際に articles を復元し reverted_at を打刻"
    )
    args = p.parse_args(argv)

    con = connect()
    summary = revert_consumer_rows(
        con, consumer=args.consumer, since_iso=args.since, apply=args.apply
    )
    mode = "APPLIED" if not summary.dry_run else "DRY-RUN"
    print(
        f"[{mode}] consumer={summary.consumer} candidates={summary.candidates} "
        f"reverted={summary.reverted} skipped_modified={summary.skipped_modified}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
