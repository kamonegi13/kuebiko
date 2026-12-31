"""Phase 0-09: data_registry.yaml 未登録の孤立 backup 30 表を安全確認・削除するスクリプト。

Usage:
    PYTHONPATH=. uv run python scripts/drop_unregistered_backup_tables.py --dry-run
    PYTHONPATH=. uv run python scripts/drop_unregistered_backup_tables.py --apply
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = ROOT / "config/data_registry.yaml"
_BACKUP_NAME_RE = re.compile(r"^(_backup_|_bak_)|_bak_d1$")


def _pg_tables() -> list[str]:
    sql = "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='r' ORDER BY relname"
    out = subprocess.check_output(
        ["docker", "exec", "postgres", "psql", "-U", "kuebiko", "-d", "kuebiko", "-tAc", sql],
        text=True,
    )
    return [line.strip() for line in out.splitlines() if line.strip()]


def _src_refs(table: str) -> int:
    pat = re.compile(r"\b" + re.escape(table) + r"\b")
    hits = 0
    for p in (ROOT / "src").rglob("*.py"):
        if pat.search(p.read_text(encoding="utf-8", errors="ignore")):
            hits += 1
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description="Drop unregistered _backup_/_bak_ tables in PG")
    ap.add_argument(
        "--apply", action="store_true", help="Execute DROP TABLE (requires approved backup first)"
    )
    args = ap.parse_args()

    registered = set(yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8"))["tables"].keys())
    pg_tables = _pg_tables()
    candidates = [t for t in pg_tables if t not in registered and _BACKUP_NAME_RE.search(t)]

    blocked: list[str] = []
    safe: list[str] = []
    for t in candidates:
        refs = _src_refs(t)
        if refs > 0:
            blocked.append(f"{t} (src_refs={refs})")
        else:
            safe.append(t)

    print(
        f"PG total={len(pg_tables)} registered={len(registered)} backup_candidates={len(candidates)} safe={len(safe)} blocked={len(blocked)}"
    )
    if blocked:
        print("BLOCKED (referenced in src/):", blocked, file=sys.stderr)
        return 2
    for t in safe:
        print(f"  {'DROP' if args.apply else 'DRY-DROP'} {t}")

    if args.apply and safe:
        stmts = " ".join(f'DROP TABLE IF EXISTS "{t}";' for t in safe)
        subprocess.run(
            [
                "docker",
                "exec",
                "postgres",
                "psql",
                "-U",
                "kuebiko",
                "-d",
                "kuebiko",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                stmts,
            ],
            check=True,
        )
        print(f"Dropped {len(safe)} tables. Remaining PG tables={len(_pg_tables())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
