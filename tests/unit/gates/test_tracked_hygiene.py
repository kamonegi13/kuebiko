"""追跡ファイルに個人のホームパスや作業痕跡が紛れ込まないことを固定する (M12 6 / RP-17)。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]

_HOME_PATH_RE = re.compile(r"(?:/Users|/home)/([A-Za-z0-9._-]+)/")
_PLACEHOLDER_USERS = frozenset(
    {
        "user",
        "username",
        "your-user",
        "example",
        "alice",
        "bob",
        "runner",
        "ubuntu",
        "vscode",
        "app",
        "kuebiko",
        "cf",
        "node",
        "claude",
    }
)
_SELF_REL = "tests/unit/gates/test_tracked_hygiene.py"


def test_tracked_files_contain_no_personal_home_paths() -> None:
    """git 追跡ファイルに実ユーザ名の /Users/<name>/ や /home/<name>/ が含まれないこと。"""
    tracked = subprocess.check_output(
        ["git", "ls-files"],
        cwd=_REPO_ROOT,
        text=True,
    ).splitlines()

    violations: list[str] = []
    for rel in tracked:
        if rel == _SELF_REL:
            continue
        p = _REPO_ROOT / rel
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for match in _HOME_PATH_RE.finditer(line):
                user = match.group(1)
                if user.lower() in _PLACEHOLDER_USERS:
                    continue
                violations.append(f"{rel}:{lineno}: {match.group(0)}")

    assert not violations, "追跡ファイルに個人ホームパスが含まれています:\n" + "\n".join(
        violations[:20]
    )
