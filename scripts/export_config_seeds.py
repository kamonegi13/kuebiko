"""DB の設定 (app_config_versions) を seed YAML へ書き出す / 差分検査する (FL-12)。

使い方:
  uv run python scripts/export_config_seeds.py [--check] [--only KEY ...] [--pir-local]

終了コード:
  0: 正常 (または --check で差分 0 件)
  1: --check で差分あり、または書き出し時の検証エラーあり
  2: 引数エラー
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.storage.seed_export import (  # noqa: E402
    all_seed_targets,
    compare_db_and_seeds,
    export_seeds,
)


def main(argv: list[str] | None = None, *, project_root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export DB config_store versions back to seed YAML"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="ファイルを書かず、DB と seed YAML の差分件数を表示する (差があれば exit 1)",
    )
    parser.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="KEY",
        help="対象とする config_key を絞る (複数指定可)",
    )
    parser.add_argument(
        "--pir-local",
        action="store_true",
        help="PIR の出力・比較先を config/local/pir.yaml に固定する",
    )
    args = parser.parse_args(argv)
    root = project_root or REPO_ROOT
    known = {t.key for t in all_seed_targets(root)}
    unknown = [k for k in args.only if k not in known]
    if unknown:
        print(f"error: unknown config key(s): {', '.join(unknown)}", file=sys.stderr)
        return 2

    only = args.only or None
    pir_to_local: bool | None = True if args.pir_local else None

    if args.check:
        diffs = compare_db_and_seeds(root, only=only, pir_to_local=pir_to_local)
        stale = [d for d in diffs if d.status in ("diff", "missing_seed")]
        for d in diffs:
            if d.status == "missing_db":
                continue
            ver_s = f"v{d.db_version}" if d.db_version is not None else "v?"
            print(f"{d.status:12s} {d.key:30s} {ver_s:5s} diffs={d.diff_count} ({d.rel_path})")
        print(f"seed_check: stale={len(stale)} total_checked={len(diffs)}")
        return 1 if stale else 0

    report = export_seeds(root, only=only, pir_to_local=pir_to_local)
    for k in report.written:
        print(f"WRITTEN   {k}")
    for k in report.unchanged:
        print(f"UNCHANGED {k}")
    for k in report.skipped_missing_db:
        print(f"SKIPPED   {k} (not in DB)")
    for k, errs in report.errors.items():
        print(f"ERROR     {k}: {'; '.join(errs)}", file=sys.stderr)
    print(
        f"seed_export: written={len(report.written)} unchanged={len(report.unchanged)} "
        f"errors={len(report.errors)}"
    )
    return 1 if report.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
