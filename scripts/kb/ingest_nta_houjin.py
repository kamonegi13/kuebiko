#!/usr/bin/env python3
"""国税庁 法人番号公表データ取込 CLI (`--fetch` 自動取得 + `--zip` / `--from-dir` 対応、KB-1-04)。

使い方:
    uv run python scripts/kb/ingest_nta_houjin.py --fetch --apply
    uv run python scripts/kb/ingest_nta_houjin.py --zip data/kb/00_zenkoku_all_20261228.zip --apply
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.kb.nta_ingest import (  # noqa: E402
    apply_nta_gov_rows,
    build_nta_sqlite,
    fetch_nta_unicode_zip,
    iter_nta_csv_rows_from_dir,
    iter_nta_csv_rows_from_zip,
)
from src.kb.nta_store import DEFAULT_NTA_SQLITE_PATH  # noqa: E402
from src.storage.db_backend import connect  # noqa: E402
from src.storage.kb_schema import ensure_kb_schema  # noqa: E402


def _infer_version_tag(path: Path) -> str:
    m = re.search(r"(\d{8})", path.name)
    return m.group(1) if m else datetime.now(UTC).strftime("%Y%m%d")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="国税庁 法人番号 Cold SQLite + nta_gov PG 投入 CLI")
    src_grp = p.add_mutually_exclusive_group(required=True)
    src_grp.add_argument(
        "--fetch", action="store_true", help="国税庁サイトから最新全国版 ZIP 自動取得"
    )
    src_grp.add_argument("--zip", type=Path, help="手動ダウンロード済み全国版 Unicode CSV ZIP")
    src_grp.add_argument("--from-dir", type=Path, help="都道府県分割 ZIP/CSV ディレクトリ")
    p.add_argument("--download-dir", type=Path, default=Path("data/kb/downloads"))
    p.add_argument("--out-sqlite", type=Path, default=DEFAULT_NTA_SQLITE_PATH)
    p.add_argument("--apply", action="store_true", help="Cold SQLite 構築 + PG nta_gov 投入を実行")
    args = p.parse_args(argv)

    if args.fetch:
        print("=== Fetching latest NTA Unicode nationwide ZIP ===")
        zip_path = fetch_nta_unicode_zip(args.download_dir)
        print(f"Downloaded: {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.1f} MB)")
        rows = iter_nta_csv_rows_from_zip(zip_path)
        version_tag = _infer_version_tag(zip_path)
    elif args.zip is not None:
        if not args.zip.exists():
            print(f"ZIP not found: {args.zip}", file=sys.stderr)
            return 1
        rows = iter_nta_csv_rows_from_zip(args.zip)
        version_tag = _infer_version_tag(args.zip)
    else:
        assert args.from_dir is not None
        rows = iter_nta_csv_rows_from_dir(args.from_dir)
        version_tag = _infer_version_tag(args.from_dir)

    if not args.apply:
        # dry-run: 件数・gov 件数のみカウント (SQLite は書かない)
        active = 0
        gov = 0
        for row in rows:
            if len(row) > 18 and not row[18].strip() and row[8].strip() != "401":
                active += 1
                if row[8].strip() in ("101", "201"):
                    gov += 1
        print(f"[dry-run] version={version_tag} active_corps={active} gov_101_201={gov}")
        return 0

    res = build_nta_sqlite(rows, args.out_sqlite, version_tag=version_tag)
    size_mb = res.sqlite_path.stat().st_size / (1024 * 1024)
    print(
        f"Built Cold NTA SQLite: {res.sqlite_path} ({size_mb:.1f} MB, "
        f"norm_keys={res.norm_keys}, active={res.total_active_corps}, gov={len(res.gov_rows)})"
    )
    con = connect()
    dialect = "postgres" if hasattr(con, "_conn") or "Pg" in type(con).__name__ else "sqlite"
    ensure_kb_schema(con, dialect=dialect)
    stats = apply_nta_gov_rows(con, res.gov_rows, version_tag=version_tag)
    print(f"APPLIED nta_gov ({version_tag}): {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
