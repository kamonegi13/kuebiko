"""Tests for scripts/restore_rehearsal.sh and scripts/restore_db.sh (M5 / HO-06 / HO-07)."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import time
from pathlib import Path

REHEARSAL_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "restore_rehearsal.sh"
RESTORE_DB_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "restore_db.sh"


def _write_exe(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _setup_fake_docker_for_rehearsal(
    bin_dir: Path,
    *,
    table_count: int = 3,
    toc_table_data: int = 3,
    articles_rows: int = 100,
    entities_rows: int = 200,
    cfg_rows: int = 10,
    model_tiers_rows: int = 2,
    max_created_at: str = "2026-12-27T17:00:00+00:00",
    restore_exit: int = 0,
) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    toc = "\\n".join(f"100{i}; 0 0 TABLE DATA public t{i} kuebiko" for i in range(toc_table_data))
    _write_exe(
        bin_dir / "docker",
        f"""
case "$1" in
  run) echo "fake-container-id"; exit 0 ;;
  rm) exit 0 ;;
  exec)
    shift
    # skip flags like -i, -e VAR=VAL, container name
    while [ $# -gt 0 ]; do
      case "$1" in
        -i|-t|-it) shift ;;
        -e) shift; shift ;;
        *) break ;;
      esac
    done
    # $1 is container name
    shift
    cmd="$1"
    shift
    case "$cmd" in
      pg_isready) exit 0 ;;
      pg_restore)
        for a in "$@"; do
          if [ "$a" = "-l" ]; then
            printf '{toc}\\n'
            exit 0
          fi
        done
        cat >/dev/null
        exit {restore_exit}
        ;;
      psql)
        case "$*" in
          *information_schema.tables*) echo {table_count} ;;
          *model_tiers*) echo {model_tiers_rows} ;;
          *max\\(created_at\\)*) echo "{max_created_at}" ;;
          *article_entities*) echo {entities_rows} ;;
          *app_config_versions*) echo {cfg_rows} ;;
          *articles*) echo {articles_rows} ;;
          *) echo 0 ;;
        esac
        exit 0
        ;;
    esac
    ;;
esac
exit 0
""",
    )


def _seed_rehearsal_repo(tmp_path: Path, *, recorded_articles: int = 100) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    backups = repo / "data" / "backups"
    backups.mkdir(parents=True)
    dump = backups / "kuebiko_20261227_180000.dump"
    payload = b"PGDMP-FAKE-DUMP"
    dump.write_bytes(payload)
    # Set mtime to 2026-12-27T18:00:00Z
    dump_epoch = 1798394400
    os.utime(dump, (dump_epoch, dump_epoch))
    sha = hashlib.sha256(payload).hexdigest()
    (backups / "last_ok.json").write_text(
        json.dumps(
            {
                "ts_epoch": int(time.time()),
                "file": dump.name,
                "bytes": len(payload),
                "sha256": sha,
                "table_data": 3,
                "tables": 3,
                "rows": {
                    "articles": recorded_articles,
                    "article_entities": 200,
                    "app_config_versions": 10,
                },
            }
        ),
        encoding="utf-8",
    )
    return repo, dump


def test_rehearsal_fails_on_row_shortfall(tmp_path: Path) -> None:
    repo, _ = _seed_rehearsal_repo(tmp_path, recorded_articles=100)
    bin_dir = tmp_path / "bin"
    # Restored articles is 50 vs recorded 100 (< 95%) -> must fail with exit 5
    _setup_fake_docker_for_rehearsal(bin_dir, articles_rows=50)

    env = {
        **os.environ,
        "KUEBIKO_REPO": str(repo),
        "KUEBIKO_DOCKER_BIN": str(bin_dir / "docker"),
    }
    res = subprocess.run(
        ["/bin/bash", str(REHEARSAL_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 5, res.stderr
    assert not (repo / "data" / "backups" / "rehearsal_ok.json").exists()
    fail_doc = json.loads(
        (repo / "data" / "backups" / "rehearsal_fail.json").read_text(encoding="utf-8")
    )
    assert "articles" in fail_doc["reason"]


def test_rehearsal_passes_and_writes_ok_json(tmp_path: Path) -> None:
    repo, dump = _seed_rehearsal_repo(tmp_path, recorded_articles=100)
    bin_dir = tmp_path / "bin"
    # Use PostgreSQL space-separated +00 timestamp format to verify Python 3.9 parsing
    _setup_fake_docker_for_rehearsal(
        bin_dir, articles_rows=100, max_created_at="2026-12-27 17:00:00.12345+00"
    )

    env = {
        **os.environ,
        "KUEBIKO_REPO": str(repo),
        "KUEBIKO_DOCKER_BIN": str(bin_dir / "docker"),
    }
    res = subprocess.run(
        ["/bin/bash", str(REHEARSAL_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    ok_doc = json.loads(
        (repo / "data" / "backups" / "rehearsal_ok.json").read_text(encoding="utf-8")
    )
    assert ok_doc["file"] == dump.name
    assert ok_doc["tables"] == 3
    assert len(ok_doc["sha256"]) == 64


def test_restore_failure_leaves_original_db_name(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    backups = repo / "data" / "backups"
    backups.mkdir(parents=True)
    (repo / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    dump = backups / "kuebiko_20261227_180000.dump"
    dump.write_bytes(b"PGDMP-FAKE-DUMP")

    log_file = tmp_path / "docker_calls.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_exe(
        bin_dir / "docker",
        f"""
echo "$@" >> "{log_file}"
if [ "$1" = "compose" ]; then
  exit 0
fi
if [ "$1" = "exec" ]; then
  shift
  while [ $# -gt 0 ]; do
    case "$1" in
      -i|-t|-it) shift ;;
      -e) shift; shift ;;
      *) break ;;
    esac
  done
  # container name
  shift
  cmd="$1"
  shift
  case "$cmd" in
    pg_restore)
      for a in "$@"; do
        if [ "$a" = "-l" ]; then
          echo "1001; 0 0 TABLE DATA public articles kuebiko"
          exit 0
        fi
      done
      # Simulate pg_restore failure into kuebiko_restore
      cat >/dev/null
      exit 1
      ;;
    pg_dump)
      printf "PGDMP-SAFETY"
      exit 0
      ;;
    dropdb|createdb)
      exit 0
      ;;
    psql)
      cat >> "{log_file}.sql"
      exit 0
      ;;
  esac
fi
exit 0
""",
    )

    env = {
        **os.environ,
        "KUEBIKO_REPO": str(repo),
        "KUEBIKO_DOCKER_BIN": str(bin_dir / "docker"),
    }
    res = subprocess.run(
        ["/bin/bash", str(RESTORE_DB_SCRIPT), str(dump), "--yes"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 5, res.stderr
    calls = log_file.read_text(encoding="utf-8")
    assert "kuebiko_restore" in calls
    # Must NEVER issue ALTER DATABASE RENAME when restore fails
    sql_log = Path(f"{log_file}.sql")
    assert not sql_log.exists() or "RENAME TO" not in sql_log.read_text(encoding="utf-8")
    # Verify same pg_restore flags as rehearsal
    assert "--no-owner --no-acl --single-transaction --exit-on-error" in calls
