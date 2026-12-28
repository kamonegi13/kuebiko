"""src.tools.claude_token_file のテスト (HO-05)。"""

from __future__ import annotations

import stat
from pathlib import Path

from src.tools.claude_token_file import sync_token_file


def test_replace_is_visible_and_0600(tmp_path: Path) -> None:
    target = tmp_path / "claude-bridge" / "oauth_token"
    sync_token_file("sk-ant-oat-first\n", path=target)
    assert target.read_text(encoding="utf-8") == "sk-ant-oat-first"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    inode1 = target.stat().st_ino

    sync_token_file("sk-ant-oat-second", path=target)
    assert target.read_text(encoding="utf-8") == "sk-ant-oat-second"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert target.stat().st_ino != inode1
    assert list(target.parent.glob("*.tmp")) == []

    sync_token_file("", path=target)
    assert target.read_text(encoding="utf-8") == ""
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
