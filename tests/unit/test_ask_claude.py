"""scripts/ask_claude.py (bridge 経由の相談 CLI) の unit test。"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import httpx
import pytest

from src.tools.claude_code_client import ClaudeCodeClient
from src.tools.llm_client import LLMConnectionError, LLMRefusalError, LLMResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import ask_claude  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    # main() が書く環境変数をテストの後に戻す
    monkeypatch.setenv("CLAUDECODE_EFFORT", "")
    monkeypatch.setenv("CLAUDECODE_USAGE_TAG", "")
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))


def _stub(monkeypatch: pytest.MonkeyPatch, result: str | Exception) -> list[str]:
    sent: list[str] = []

    async def fake(prompt: str, model: str, bridge_url: str, timeout_seconds: float) -> LLMResponse:
        sent.append(prompt)
        if isinstance(result, Exception):
            raise result
        return LLMResponse(
            text=result, model=model, input_tokens=1, output_tokens=1, duration_seconds=0.1
        )

    monkeypatch.setattr(ask_claude, "ask", fake)
    return sent


def test_prompt_contains_files_stdin_and_question_last() -> None:
    prompt = ask_claude.build_prompt("質問", {"a.py": "x = 1"}, "diff")
    assert '<file path="a.py">\nx = 1\n</file>' in prompt
    assert "<stdin>\ndiff\n</stdin>" in prompt
    assert prompt.endswith("質問")


def test_too_long_prompt_is_rejected() -> None:
    with pytest.raises(ValueError, match="長すぎ"):
        ask_claude.build_prompt("q", {}, "x" * ask_claude.MAX_PROMPT_CHARS)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (".env", True),
        (".env.local", True),
        ("CLAUDE.local.md", True),
        ("claude.LOCAL.md", True),
        (".ENV", True),
        (".env.example", False),
        ("AGENTS.md", False),
    ],
)
def test_secret_paths(name: str, expected: bool) -> None:
    assert ask_claude.is_secret_path(Path(name)) is expected


def test_secret_behind_symlink_is_rejected(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("K=v")
    link = tmp_path / "notes.txt"
    link.symlink_to(tmp_path / ".env")
    assert ask_claude.is_secret_path(link) is True


def test_success_prints_and_saves(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sent = _stub(monkeypatch, "回答")
    monkeypatch.setattr(sys, "stdin", io.StringIO("差分"))
    out = tmp_path / "a.md"
    assert ask_claude.main(["質問", "--stdin", "--out", str(out)]) == ask_claude.EXIT_OK
    assert "差分" in sent[0]
    assert out.read_text(encoding="utf-8") == "回答"
    assert capsys.readouterr().out.strip() == "回答"


@pytest.mark.parametrize(
    ("result", "code"),
    [
        (LLMRefusalError("拒否"), ask_claude.EXIT_REFUSED),
        (LLMConnectionError("不通"), ask_claude.EXIT_FAILED),
        ("  ", ask_claude.EXIT_FAILED),
    ],
)
def test_failure_exit_codes(
    monkeypatch: pytest.MonkeyPatch, result: str | Exception, code: int
) -> None:
    _stub(monkeypatch, result)
    assert ask_claude.main(["質問"]) == code


def test_bad_input_does_not_call_claude(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    sent = _stub(monkeypatch, "回答")
    assert ask_claude.main([""]) == ask_claude.EXIT_BAD_INPUT
    assert ask_claude.main(["q", "--file", str(tmp_path / "none")]) == ask_claude.EXIT_BAD_INPUT
    assert ask_claude.main(["q", "--file", str(tmp_path / ".env")]) == ask_claude.EXIT_BAD_INPUT
    assert sent == []


@pytest.mark.parametrize(
    "extra", [["--stdin"], ["--tag", "日本語"], ["--out", "/no/such/dir/a.md"]]
)
def test_errors_found_before_spending_quota(
    monkeypatch: pytest.MonkeyPatch, extra: list[str]
) -> None:
    sent = _stub(monkeypatch, "回答")
    assert ask_claude.main(["質問", *extra]) == ask_claude.EXIT_BAD_INPUT
    assert sent == []


def test_tag_and_effort_reach_bridge(monkeypatch: pytest.MonkeyPatch) -> None:
    bodies: list[dict[str, object]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json={"text": "回答"})

    def make(model: str, bridge_url: str, timeout_seconds: float) -> ClaudeCodeClient:
        return ClaudeCodeClient(model, bridge_url, timeout_seconds, httpx.MockTransport(handler))

    monkeypatch.setattr(ask_claude, "ClaudeCodeClient", make)
    assert ask_claude.main(["質問", "--tag", "review:x", "--effort", "low"]) == ask_claude.EXIT_OK
    assert (bodies[0]["tag"], bodies[0]["effort"]) == ("review:x", "low")
    assert bodies[0]["model"] == ask_claude.DEFAULT_MODEL
