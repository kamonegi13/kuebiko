"""Tests for scripts/check_unpushed_private_terms.sh --tree mode (RP-16)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_unpushed_private_terms.sh"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


def test_tree_mode_counts_without_printing(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "tester")
    _git(repo, "config", "user.email", "tester@example.com")

    secret_token = "xylophone-sentinel-9917"
    terms = tmp_path / "terms.txt"
    terms.write_text(f"# comment\n{secret_token}\n", encoding="utf-8")

    (repo / "clean.txt").write_text("neutral text\n", encoding="utf-8")
    (repo / "dirty.txt").write_text(
        f"line one {secret_token}\nline two {secret_token}\n",
        encoding="utf-8",
    )
    _git(repo, "add", "clean.txt", "dirty.txt")
    _git(repo, "commit", "-m", "initial")

    env = {**os.environ, "PUSH_GUARD_TERMS_FILE": str(terms)}
    res = subprocess.run(
        ["bash", str(SCRIPT), "--tree"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 1
    combined = res.stdout + res.stderr
    assert secret_token not in combined
    assert "line one" not in combined
    assert "2" in combined

    # Clean up the offending file and verify count returns 0 / exit 0.
    (repo / "dirty.txt").write_text("重要分野の日本の組織\n", encoding="utf-8")
    _git(repo, "add", "dirty.txt")
    _git(repo, "commit", "-m", "sanitize")

    res_ok = subprocess.run(
        ["bash", str(SCRIPT), "--tree"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_ok.returncode == 0
    assert "0" in (res_ok.stdout + res_ok.stderr)
    assert secret_token not in (res_ok.stdout + res_ok.stderr)


def test_rejects_non_noreply_author(tmp_path: Path) -> None:
    """RP-25: pre-push の noreply 検査が個人メールを拒否し noreply を通す。"""
    noreply_script = Path(__file__).resolve().parents[2] / "scripts" / "check_noreply_author.sh"
    repo = tmp_path / "repo_noreply"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "tester")
    _git(repo, "config", "user.email", "personal@example.com")

    (repo / "a.txt").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-m", "initial personal")

    res_bad = subprocess.run(
        ["bash", str(noreply_script)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_bad.returncode == 1
    assert "noreply" in (res_bad.stdout + res_bad.stderr)

    # Fix email on the unpushed commit -> must pass.
    _git(repo, "config", "user.email", "12345+tester@users.noreply.github.com")
    _git(repo, "commit", "--amend", "--no-edit", "--reset-author")

    res_good = subprocess.run(
        ["bash", str(noreply_script)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_good.returncode == 0
    assert "OK:" in res_good.stdout
