"""Tests for scripts/offsite_backup.sh (M5 / HO-01)."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "offsite_backup.sh"


def _write_exe(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _setup_fake_tools(bin_dir: Path, *, tm_included: bool = True) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    # Fake age: wraps stdin or input file with "age-encryption.org/v1\n" + hex-encoded payload
    # so plaintext bytes never appear literally in the output and output >= input size.
    _write_exe(
        bin_dir / "age",
        """
out=""
in_file=""
while [ $# -gt 0 ]; do
  case "$1" in
    -r) shift; shift ;;
    -o) shift; out="$1"; shift ;;
    -*) shift ;;
    *) in_file="$1"; shift ;;
  esac
done
/usr/bin/python3 - "$out" "$in_file" <<'PY'
import binascii, sys
out, in_file = sys.argv[1], sys.argv[2]
data = open(in_file, "rb").read() if in_file else sys.stdin.buffer.read()
enc = b"age-encryption.org/v1\\n" + binascii.hexlify(data) + b"\\n"
with open(out, "wb") as f:
    f.write(enc)
PY
""",
    )
    tm_line = "[Included] /dest" if tm_included else "[Excluded] /dest"
    _write_exe(
        bin_dir / "tmutil",
        f"""
case "$1" in
  isexcluded) echo "{tm_line}" ;;
  latestbackup) echo "/Volumes/TM/2026-12-27-120000" ;;
  *) exit 0 ;;
esac
""",
    )


def _seed_repo(tmp_path: Path) -> tuple[Path, Path, Path]:
    repo = tmp_path / "repo"
    backups = repo / "data" / "backups"
    backups.mkdir(parents=True)
    (repo / "scripts" / "lib").mkdir(parents=True)
    # Symlink deploy_lock.sh from real repo
    real_lock = Path(__file__).resolve().parents[2] / "scripts" / "lib" / "deploy_lock.sh"
    (repo / "scripts" / "lib" / "deploy_lock.sh").symlink_to(real_lock)
    # Seed model_registry.py with RESIDENT_SLOTS
    (repo / "src" / "tools").mkdir(parents=True)
    (repo / "src" / "tools" / "model_registry.py").write_text(
        'RESIDENT_SLOTS = {"S": "kuebiko-sft:s27det28c", "N": "kuebiko-sft:n21b_sft"}\n',
        encoding="utf-8",
    )
    dump = backups / "kuebiko_20261227_180000.dump"
    dump_bytes = b"PGDMP-SECRET-CANARY-DB-PAYLOAD" * 20
    dump.write_bytes(dump_bytes)
    sha = hashlib.sha256(dump_bytes).hexdigest()
    (backups / "last_ok.json").write_text(
        json.dumps(
            {
                "ts_epoch": int(time.time()) - 60,
                "file": dump.name,
                "bytes": len(dump_bytes),
                "sha256": sha,
                "table_data": 10,
                "tables": 10,
                "rows": {"articles": 5, "article_entities": 5, "app_config_versions": 1},
            }
        ),
        encoding="utf-8",
    )
    (repo / ".env").write_text("SECRET_CANARY_TOKEN=super-secret-value-12345\n", encoding="utf-8")

    home = tmp_path / "home"
    home.mkdir()
    dest = tmp_path / "offsite_dest"
    dest.mkdir()
    return repo, home, dest


def _write_conf(
    conf: Path, dest: Path, *, keep_daily: int = 7, keep_weekly: int = 4, tm_required: int = 1
) -> None:
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(
        f"DEST={dest}\n"
        "AGE_RECIPIENT=age1testrecipient000000000000000000000000000000000000000000\n"
        f"KEEP_DAILY={keep_daily}\n"
        f"KEEP_WEEKLY={keep_weekly}\n"
        f"TM_REQUIRED={tm_required}\n",
        encoding="utf-8",
    )


def _run_offsite(
    repo: Path,
    home: Path,
    bin_dir: Path,
    conf: Path,
    *args: str,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "HOME": str(home),
        "KUEBIKO_REPO": str(repo),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        **(extra_env or {}),
    }
    return subprocess.run(
        ["/bin/bash", str(SCRIPT), "--conf", str(conf), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_refuses_destination_inside_repo(tmp_path: Path) -> None:
    repo, home, _ = _seed_repo(tmp_path)
    bin_dir = tmp_path / "bin"
    _setup_fake_tools(bin_dir)

    # Case 1: inside repo
    bad_dest = repo / "data" / "offsite_bad"
    bad_dest.mkdir(parents=True)
    conf = tmp_path / "offsite.conf"
    _write_conf(conf, bad_dest)
    res = _run_offsite(repo, home, bin_dir, conf)
    assert res.returncode == 2

    # Case 2: inside $HOME/git
    git_dest = home / "git" / "sub_backup"
    git_dest.mkdir(parents=True)
    _write_conf(conf, git_dest)
    res2 = _run_offsite(repo, home, bin_dir, conf)
    assert res2.returncode == 2


def test_no_plaintext_written_to_destination(tmp_path: Path) -> None:
    repo, home, dest = _seed_repo(tmp_path)
    bin_dir = tmp_path / "bin"
    _setup_fake_tools(bin_dir)
    conf = tmp_path / "offsite.conf"
    _write_conf(conf, dest)

    res = _run_offsite(repo, home, bin_dir, conf, "--force")
    assert res.returncode == 0, res.stderr

    # Verify daily/<YYYYmmdd>/manifest.json and encrypted .age files exist
    daily_dirs = list((dest / "daily").glob("[0-9]" * 8))
    assert len(daily_dirs) == 1
    day_dir = daily_dirs[0]
    assert (day_dir / "manifest.json").exists()
    assert (day_dir / "db.dump.age").exists()
    assert (day_dir / "secrets.tar.age").exists()

    # No file under dest may contain the plaintext secret canary or DB payload
    for p in dest.rglob("*"):
        if p.is_file():
            raw = p.read_bytes()
            assert b"super-secret-value-12345" not in raw, f"plaintext secret in {p}"
            assert b"PGDMP-SECRET-CANARY" not in raw, f"plaintext dump in {p}"

    ok_json = json.loads((repo / "data" / "offsite_backup_ok.json").read_text(encoding="utf-8"))
    assert ok_json["source_file"] == "kuebiko_20261227_180000.dump"
    assert ok_json["dest_free_gb"] >= 0


def test_prunes_only_dated_dirs(tmp_path: Path) -> None:
    repo, home, dest = _seed_repo(tmp_path)
    bin_dir = tmp_path / "bin"
    _setup_fake_tools(bin_dir)
    conf = tmp_path / "offsite.conf"
    _write_conf(conf, dest, keep_daily=3, keep_weekly=2)

    daily = dest / "daily"
    daily.mkdir(parents=True)
    # 5 dated dirs + 1 non-dated dir that must NEVER be pruned
    for d in ("20261201", "20261202", "20261203", "20261204", "20261205"):
        (daily / d).mkdir()
        (daily / d / "marker").write_text("ok", encoding="utf-8")
    keep_manual = daily / "manual-notes"
    keep_manual.mkdir()
    (keep_manual / "readme.txt").write_text("do not delete", encoding="utf-8")

    res = _run_offsite(repo, home, bin_dir, conf, "--force")
    assert res.returncode == 0, res.stderr

    assert keep_manual.exists()
    assert (keep_manual / "readme.txt").exists()
    dated = sorted(
        p.name for p in daily.iterdir() if p.is_dir() and len(p.name) == 8 and p.name.isdigit()
    )
    assert len(dated) == 3
    assert "20261201" not in dated
    assert "20261202" not in dated


def test_copies_only_resident_model_blobs(tmp_path: Path) -> None:
    repo, home, dest = _seed_repo(tmp_path)
    bin_dir = tmp_path / "bin"
    _setup_fake_tools(bin_dir)
    conf = tmp_path / "offsite.conf"
    _write_conf(conf, dest)

    models_dir = tmp_path / "ollama_models"
    blobs = models_dir / "blobs"
    blobs.mkdir(parents=True)

    def _add_blob(content: bytes) -> str:
        digest = hashlib.sha256(content).hexdigest()
        (blobs / f"sha256-{digest}").write_bytes(content)
        return f"sha256:{digest}"

    d_s = _add_blob(b"resident-s-weights")
    d_n = _add_blob(b"resident-n-weights")
    d_emb = _add_blob(b"embed-weights")
    d_unused = _add_blob(b"retired-unused-model-weights")

    def _write_manifest(rel: str, digest: str) -> None:
        p = models_dir / "manifests" / "registry.ollama.ai" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps({"config": {"digest": digest}, "layers": [{"digest": digest}]}),
            encoding="utf-8",
        )

    _write_manifest("library/kuebiko-sft/s27det28c", d_s)
    _write_manifest("library/kuebiko-sft/n21b_sft", d_n)
    _write_manifest("library/snowflake-arctic-embed2/latest", d_emb)
    _write_manifest("library/kuebiko-sft/retired_old", d_unused)

    res = _run_offsite(
        repo,
        home,
        bin_dir,
        conf,
        "--force",
        "--models",
        extra_env={"OLLAMA_MODELS_DIR": str(models_dir)},
    )
    assert res.returncode == 0, res.stderr

    copied_blobs = {p.name for p in (dest / "models" / "blobs").iterdir()}
    expected = {d.replace(":", "-") for d in (d_s, d_n, d_emb)}
    assert copied_blobs == expected
    assert d_unused.replace(":", "-") not in copied_blobs
