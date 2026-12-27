"""Tests for scripts/install_orbstack_watchdog_launchagent.sh (M4 / HO-16)."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts" / "install_orbstack_watchdog_launchagent.sh"
)


def _write_exe(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def test_verify_returns_1_on_difference(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    loaded_flag = tmp_path / "loaded"
    _write_exe(
        bin_dir / "launchctl",
        f"""
case "$1" in
  bootstrap) touch "{loaded_flag}"; exit 0 ;;
  bootout) rm -f "{loaded_flag}"; exit 0 ;;
  print) test -f "{loaded_flag}" && exit 0 || exit 1 ;;
esac
exit 0
""",
    )
    env = {
        **os.environ,
        "HOME": str(home),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
    }

    # Not installed yet -> exit 2
    res_missing = subprocess.run(
        ["/bin/bash", str(SCRIPT), "--verify"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_missing.returncode == 2

    # Install -> verify passes with 0
    res_inst = subprocess.run(
        ["/bin/bash", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_inst.returncode == 0, res_inst.stderr

    res_ok = subprocess.run(
        ["/bin/bash", str(SCRIPT), "--verify"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_ok.returncode == 0

    # Tamper with plist -> exit 1
    plist = home / "Library" / "LaunchAgents" / "io.kuebiko.orbstack-watchdog.plist"
    plist.write_text(plist.read_text(encoding="utf-8") + "<!-- drifted -->\n", encoding="utf-8")
    res_diff = subprocess.run(
        ["/bin/bash", str(SCRIPT), "--verify"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_diff.returncode == 1

    # Re-install then unload -> exit 3
    subprocess.run(["/bin/bash", str(SCRIPT)], env=env, check=True, capture_output=True)
    loaded_flag.unlink()
    res_unloaded = subprocess.run(
        ["/bin/bash", str(SCRIPT), "--verify"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_unloaded.returncode == 3
