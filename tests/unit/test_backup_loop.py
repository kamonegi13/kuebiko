"""Tests for scripts/backup_loop.sh (M5 / HO-06 / HO-08)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backup_loop.sh"


def _write_exe(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _setup_fake_pg_tools(
    bin_dir: Path,
    *,
    dump_bytes: int = 2000,
    dump_exit: int = 0,
    restore_exit: int = 0,
    table_data_lines: int = 3,
    db_tables: int = 3,
) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    _write_exe(
        bin_dir / "pg_dump",
        f"""
out=""
while [ $# -gt 0 ]; do
  if [ "$1" = "-f" ]; then shift; out="$1"; fi
  shift
done
if [ {dump_exit} -ne 0 ]; then
  exit {dump_exit}
fi
dd if=/dev/zero bs={dump_bytes} count=1 of="$out" 2>/dev/null
""",
    )
    toc = "\\n".join(
        f"100{i}; 0 0 TABLE DATA public tbl_{i} kuebiko" for i in range(table_data_lines)
    )
    _write_exe(
        bin_dir / "pg_restore",
        f"""
if [ {restore_exit} -ne 0 ]; then
  exit {restore_exit}
fi
printf '{toc}\\n'
""",
    )
    _write_exe(
        bin_dir / "psql",
        f"""
case "$*" in
  *information_schema.tables*) echo {db_tables} ;;
  *articles*) echo 120 ;;
  *article_entities*) echo 450 ;;
  *app_config_versions*) echo 12 ;;
  *) echo 0 ;;
esac
""",
    )


def _run_backup(
    backup_dir: Path, bin_dir: Path, **extra_env: str
) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "BACKUP_DIR": str(backup_dir),
        "BACKUP_RUN_ONCE": "1",
        "BACKUP_SKIP_INITIAL_SLEEP": "1",
        **extra_env,
    }
    return subprocess.run(
        ["sh", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_bad_dump_keeps_old_generations(tmp_path: Path) -> None:
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    bin_dir = tmp_path / "bin"

    # Seed 10 old dumps (> 14 days old, 4000 bytes each)
    old_mtime = time.time() - 20 * 86400
    for i in range(10):
        f = backup_dir / f"kuebiko_2026110{i}_180000.dump"
        f.write_bytes(b"x" * 4000)
        os.utime(f, (old_mtime + i, old_mtime + i))

    # Case 1: pg_restore -l fails -> must NOT delete any old dump
    _setup_fake_pg_tools(bin_dir, dump_bytes=4000, restore_exit=1)
    res = _run_backup(backup_dir, bin_dir)
    assert res.returncode == 0
    assert len(list(backup_dir.glob("kuebiko_*.dump"))) == 10
    assert len(list(backup_dir.glob("kuebiko_*.dump.bad"))) == 1
    assert (backup_dir / "last_fail.json").exists()
    fail_data = json.loads((backup_dir / "last_fail.json").read_text(encoding="utf-8"))
    assert "pg_restore" in fail_data["reason"]
    assert not (backup_dir / "last_ok.json").exists()

    # Case 2: dump size < 50% of previous dump -> must fail and preserve all 10 old dumps
    _setup_fake_pg_tools(bin_dir, dump_bytes=1000, restore_exit=0)
    res2 = _run_backup(backup_dir, bin_dir)
    assert res2.returncode == 0
    assert len(list(backup_dir.glob("kuebiko_*.dump"))) == 10
    fail_data2 = json.loads((backup_dir / "last_fail.json").read_text(encoding="utf-8"))
    assert "size" in fail_data2["reason"]


def test_rotation_keeps_seven_newest(tmp_path: Path) -> None:
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    bin_dir = tmp_path / "bin"

    # Create 9 dumps all older than 14 days (20..28 days ago)
    now = time.time()
    for i in range(9):
        f = backup_dir / f"kuebiko_202611{10 + i:02d}_180000.dump"
        f.write_bytes(b"a" * 2000)
        ts = now - (28 - i) * 86400
        os.utime(f, (ts, ts))

    # Also seed 3 old .bad files -> rotation should keep newest 2
    for i in range(3):
        b = backup_dir / f"kuebiko_2026110{i}_180000.dump.bad"
        b.write_bytes(b"bad")
        os.utime(b, (now - (10 - i) * 3600, now - (10 - i) * 3600))

    _setup_fake_pg_tools(bin_dir, dump_bytes=2000, table_data_lines=3, db_tables=3)
    res = _run_backup(backup_dir, bin_dir)
    assert res.returncode == 0

    dumps = sorted(backup_dir.glob("kuebiko_*.dump"))
    # 9 old + 1 new = 10 total; newest 7 kept regardless of age, oldest 3 (>14d) deleted -> 7 left
    assert len(dumps) == 7
    assert len(list(backup_dir.glob("kuebiko_*.dump.bad"))) == 2

    ok_data = json.loads((backup_dir / "last_ok.json").read_text(encoding="utf-8"))
    assert ok_data["bytes"] == 2000
    assert ok_data["table_data"] == 3
    assert ok_data["tables"] == 3
    assert len(ok_data["sha256"]) == 64
    assert ok_data["rows"] == {
        "articles": 120,
        "article_entities": 450,
        "app_config_versions": 12,
    }


def test_next_run_is_18utc(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    _setup_fake_pg_tools(bin_dir)

    # 2026-12-27 10:00:00 UTC -> next run is 2026-12-27 18:00:00 UTC (epoch + 8h)
    base_10z = 1798365600  # 2026-12-27T10:00:00Z
    res1 = _run_backup(
        tmp_path / "b1",
        bin_dir,
        BACKUP_PRINT_NEXT_ONLY="1",
        BACKUP_NOW_EPOCH=str(base_10z),
    )
    assert res1.returncode == 0
    next1 = int(res1.stdout.strip())
    assert next1 % 86400 == 64800
    assert next1 == base_10z + 8 * 3600

    # 2026-12-27 18:00:00 UTC -> next run is next day 18:00:00 UTC (+24h)
    base_18z = base_10z + 8 * 3600
    res2 = _run_backup(
        tmp_path / "b2",
        bin_dir,
        BACKUP_PRINT_NEXT_ONLY="1",
        BACKUP_NOW_EPOCH=str(base_18z),
    )
    assert res2.returncode == 0
    next2 = int(res2.stdout.strip())
    assert next2 % 86400 == 64800
    assert next2 == base_18z + 86400

    # 2026-12-27 20:30:00 UTC -> next run is next day 18:00:00 UTC (+21.5h)
    base_2030z = base_18z + 2 * 3600 + 1800
    res3 = _run_backup(
        tmp_path / "b3",
        bin_dir,
        BACKUP_PRINT_NEXT_ONLY="1",
        BACKUP_NOW_EPOCH=str(base_2030z),
    )
    assert res3.returncode == 0
    next3 = int(res3.stdout.strip())
    assert next3 % 86400 == 64800
    assert next3 == base_18z + 86400
