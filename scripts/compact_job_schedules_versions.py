"""Phase 0-07: app_config_versions (job_schedules) の一回限り履歴圧縮スクリプト。

Usage:
    PYTHONPATH=. uv run python scripts/compact_job_schedules_versions.py --dry-run
    PYTHONPATH=. uv run python scripts/compact_job_schedules_versions.py --apply
"""

from __future__ import annotations

import argparse
import sys

from src.scheduler.job_registry import JOBS_KEY
from src.storage.config_store import compact_config_versions, list_history


def main() -> int:
    ap = argparse.ArgumentParser(description="Compact job_schedules history in app_config_versions")
    ap.add_argument("--keep-latest", type=int, default=50)
    ap.add_argument("--apply", action="store_true", help="Actually delete intermediate rows")
    args = ap.parse_args()

    dry_run = not args.apply
    before = len(list_history(JOBS_KEY, limit=10_000))
    n = compact_config_versions(JOBS_KEY, keep_latest=args.keep_latest, dry_run=dry_run)
    mode = "DRY-RUN" if dry_run else "APPLIED"
    print(
        f"[{mode}] key={JOBS_KEY} total_before={before} would_delete={n} keep_latest={args.keep_latest}"
    )
    if not dry_run:
        after = len(list_history(JOBS_KEY, limit=10_000))
        print(f"[APPLIED] total_after={after}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
