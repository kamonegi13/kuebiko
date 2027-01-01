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


def test_token_file_takes_precedence_over_env_file(tmp_path: Path, monkeypatch: object) -> None:
    """HO-05: BRIDGE_TOKEN_FILE があれば BRIDGE_ENV_FILE より優先して読む。"""
    import pytest

    mp = monkeypatch
    assert isinstance(mp, pytest.MonkeyPatch)
    tok = tmp_path / "oauth_token"
    env_f = tmp_path / ".env"
    tok.write_text("from-token-file\n", encoding="utf-8")
    env_f.write_text("CLAUDE_CODE_OAUTH_TOKEN=from-env-file\n", encoding="utf-8")

    mp.setenv("BRIDGE_TOKEN_FILE", str(tok))
    mp.setenv("BRIDGE_ENV_FILE", str(env_f))
    mp.setenv("CLAUDE_CODE_OAUTH_TOKEN", "from-process-env")
    assert bridge.resolve_oauth_token() == "from-token-file"

    # 空ファイルなら空を返す (env_file に落ちない)
    tok.write_text("", encoding="utf-8")
    assert bridge.resolve_oauth_token() == ""

    # 読めないときはエラーを記録し空を返す
    tok.unlink()
    assert bridge.resolve_oauth_token() == ""
    assert bridge._TOKEN_FILE_ERROR.get("reason")


def test_format_cli_failure_extracts_json_result_past_clip_limit() -> None:
    """exit != 0 時に 400 字超の JSON stdout から result 本文を優先抽出すること。"""
    import json

    payload = {
        "duration_api_ms": 0,
        "stop_reason": "stop_sequence",
        "session_id": "x" * 40,
        "usage": {"padding": "y" * 420},
        "subtype": "error_auth",
        "is_error": True,
        "result": "Invalid OAuth token: please login again",
    }
    raw = json.dumps(payload).encode("utf-8")
    detail = bridge.format_cli_failure(raw, b"")
    assert "Invalid OAuth token" in detail
    assert "error_auth" in detail


def test_format_cli_failure_prefers_stderr_when_present() -> None:
    assert bridge.format_cli_failure(b'{"result":"ignored"}', b"stderr boom") == "stderr boom"
