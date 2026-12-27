#!/usr/bin/env python3
"""AN-07: critical_infra 分野の過去 30 日分を常設の問いへ遡及収穫する。

既定は dry-run (件数表示のみ)。``--apply`` を付けたときだけ ``situation_evidence`` へ書き込む。
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.assessment.situation_store import SituationStore
from src.assessment.standing import harvest_standing_evidence
from src.storage.run_history import DEFAULT_DB_PATH, RunHistoryRepository


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="situation_evidence に書き込む")
    parser.add_argument("--hours", type=float, default=720.0, help="遡る時間 (既定 720h = 30日)")
    parser.add_argument("--cap", type=int, default=200, help="問いあたり追加上限 (既定 200)")
    parser.add_argument("--pool-limit", type=int, default=5000, help="候補プール上限 (既定 5000)")
    parser.add_argument("--sector", default="critical_infra", help="対象 victim_sector")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="DB パス")
    args = parser.parse_args(argv)

    now_iso = datetime.now(UTC).isoformat()
    repo = RunHistoryRepository(db_path=args.db)
    store = SituationStore(db_path=args.db)
    count = harvest_standing_evidence(
        store=store,
        repo=repo,
        db_path=args.db,
        now_iso=now_iso,
        lookback_hours=args.hours,
        cap=args.cap,
        sector=args.sector,
        pool_limit=args.pool_limit,
        dry_run=not args.apply,
    )
    mode = "APPLIED" if args.apply else "DRY-RUN"
    print(f"[{mode}] sector={args.sector} hours={args.hours} cap={args.cap} added={count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
