#!/usr/bin/env python3
"""NVD CPE キャッシュ (data/cache/nvd_cache.json) → KB ベンダー・製品投入 CLI (KB-1-03)。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.kb.nvd_ingest import (  # noqa: E402
    DEFAULT_NVD_CACHE_PATH,
    apply_nvd_rows,
    build_nvd_bundle,
)
from src.storage.db_backend import connect  # noqa: E402
from src.storage.kb_schema import ensure_kb_schema  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="NVD CPE → KB ベンダー・製品投入 CLI")
    p.add_argument("--cache", type=Path, default=DEFAULT_NVD_CACHE_PATH)
    p.add_argument("--apply", action="store_true", help="PG/SQLite kb_* へ投入")
    args = p.parse_args(argv)

    if not args.cache.exists():
        print(f"nvd cache not found: {args.cache}", file=sys.stderr)
        return 1
    raw = json.loads(args.cache.read_text(encoding="utf-8"))
    bundle = build_nvd_bundle(raw)
    print(
        f"=== NVD CPE bundle: vendors={bundle.vendor_count} products={bundle.product_count} "
        f"aliases={len(bundle.aliases)} relations={len(bundle.relations)} ==="
    )
    if not args.apply:
        print("[dry-run] validation passed. Pass --apply to write to kb_*.")
        return 0
    con = connect()
    dialect = "postgres" if hasattr(con, "_conn") or "Pg" in type(con).__name__ else "sqlite"
    ensure_kb_schema(con, dialect=dialect)
    version_tag = datetime.now(UTC).strftime("%Y%m%d")
    stats = apply_nvd_rows(con, bundle, version_tag=version_tag)
    print(f"APPLIED nvd_cpe ({version_tag}): {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
