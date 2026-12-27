"""Tests for scripts/claude_code_bridge.py (HO-20, HO-18)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import claude_code_bridge as bridge  # noqa: E402


def test_cli_args_disable_session_persistence() -> None:
    """HO-20: bridge CLI args disable MCP config and session persistence."""
    assert "--strict-mcp-config" in bridge.CLI_ISOLATION_ARGS
    assert "--no-session-persistence" in bridge.CLI_ISOLATION_ARGS
