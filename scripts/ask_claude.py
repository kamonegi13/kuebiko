"""ホストの claude-code-bridge 経由で Claude に 1 回だけ相談する CLI。

Antigravity など Claude Code 以外のエージェントが、設計の相談・差分のレビュー・
セカンドオピニオンを頼むための入口 (AGENTS.md §14)。Claude の契約の枠を使う。

bridge はツールなしの 1 往復のテキスト生成なので、**Claude はリポジトリを読めない**。
判断に要るファイル・差分は ``--file`` か標準入力 (``--stdin``) で渡す。

使い方:
    git diff main...HEAD | uv run python scripts/ask_claude.py --stdin --tag review:foo \\
        "この差分を AGENTS.md の規約に照らしてレビューしてください" --file AGENTS.md
    uv run python scripts/ask_claude.py --health     # 疎通と使用量 (生成しない)

終了コード: 0 = 成功 / 1 = 失敗 / 2 = 引数・入力の誤り / 3 = Claude が拒否
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import httpx

# スクリプト単体実行でも src を import できるよう repo root を追加
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.tools.claude_code_client import ClaudeCodeClient  # noqa: E402
from src.tools.llm_client import LLMError, LLMRefusalError, LLMResponse  # noqa: E402

# .env の CLAUDE_CODE_BRIDGE_URL はコンテナ内の名前なので、ホストからは読まない
HOST_BRIDGE_URL = "http://127.0.0.1:8010"
DEFAULT_MODEL = "claude-opus-5-6"
DEFAULT_EFFORT = "high"
DEFAULT_TIMEOUT_SECONDS = 900.0
HEALTH_TIMEOUT_SECONDS = 30.0
MAX_PROMPT_CHARS = 600_000

# ClaudeCodeClient は合わない作業名を黙って捨てるので、先に検証する
TAG_RE = re.compile(r"^[A-Za-z0-9_.:/-]{1,80}$")

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BAD_INPUT = 2
EXIT_REFUSED = 3


def is_secret_path(path: Path) -> bool:
    """外部へ送ってはいけないファイル (.env 系・私的な文脈) なら True。"""
    # macOS は大文字小文字を区別しない。リンクは元の名前と実体の両方を見る
    names = {path.name.lower(), path.resolve().name.lower()}
    return any(
        n in {".env", "claude.local.md"} or (n.startswith(".env.") and n != ".env.example")
        for n in names
    )


def read_files(paths: Sequence[Path]) -> dict[str, str]:
    """渡すファイルを読む。秘密のファイルは ValueError。"""
    secrets = [str(p) for p in paths if is_secret_path(p)]
    if secrets:
        raise ValueError(f"秘密を含むファイルは送れません: {', '.join(secrets)}")
    return {str(p): p.read_text(encoding="utf-8") for p in paths}


def build_prompt(question: str, files: Mapping[str, str], piped: str) -> str:
    """質問・ファイル・標準入力を 1 つの依頼文にまとめる (純関数)。"""
    if not question.strip():
        raise ValueError("質問が空です")
    attachments = [f'<file path="{path}">\n{body}\n</file>' for path, body in files.items()]
    if piped.strip():
        attachments.append(f"<stdin>\n{piped}\n</stdin>")
    prompt = "\n\n".join([*attachments, question.strip()])
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"依頼文が長すぎます: {len(prompt)} 字 (上限 {MAX_PROMPT_CHARS})")
    return prompt


def read_piped() -> str:
    """標準入力を読む。空なら ValueError (差分なしのレビューで枠を使わない)。"""
    piped = sys.stdin.read()
    if not piped.strip():
        raise ValueError("標準入力が空です (差分が無い、または前のコマンドの失敗)")
    return piped


def check_options(tag: str, out: Path | None) -> None:
    """枠を使う前に分かる誤りを ValueError にする。"""
    if not TAG_RE.match(tag):
        raise ValueError(f"--tag は英数字と _ . : / - の 80 字まで: {tag!r}")
    if out is not None and not out.parent.is_dir():
        raise ValueError(f"--out の保存先フォルダがありません: {out.parent}")


def route_logs_to_stderr() -> None:
    """構造化ログの出力先を標準出力から標準エラーへ移す。"""
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler) and handler.stream is sys.stdout:
            handler.setStream(sys.stderr)


async def ask(prompt: str, model: str, bridge_url: str, timeout_seconds: float) -> LLMResponse:
    client = ClaudeCodeClient(model=model, bridge_url=bridge_url, timeout_seconds=timeout_seconds)
    return await client.generate(prompt)


def show_health(bridge_url: str) -> int:
    try:
        resp = httpx.get(f"{bridge_url}/health", timeout=HEALTH_TIMEOUT_SECONDS)
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError) as e:
        print(f"bridge に接続できません ({bridge_url}): {e}", file=sys.stderr)
        return EXIT_FAILED
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return EXIT_OK if data.get("ok") else EXIT_FAILED


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="bridge 経由で Claude に 1 回相談する")
    p.add_argument("question", nargs="?", default="", help="質問・依頼")
    p.add_argument("--file", action="append", type=Path, default=[], help="渡すファイル (複数可)")
    p.add_argument("--stdin", action="store_true", help="標準入力も渡す (空ならエラー)")
    p.add_argument("--tag", default="ask:adhoc", help="使用量の集計用の作業名")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument(
        "--effort", default=DEFAULT_EFFORT, choices=["low", "medium", "high", "xhigh", "max"]
    )
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    p.add_argument("--out", type=Path, help="回答の保存先 (標準出力にも出す)")
    p.add_argument("--bridge-url", default=HOST_BRIDGE_URL)
    p.add_argument("--health", action="store_true", help="疎通と使用量だけを表示")
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.health:
        return show_health(args.bridge_url)
    # 標準出力は回答だけにする (ログは標準エラーへ)
    route_logs_to_stderr()
    try:
        check_options(args.tag, args.out)
        piped = read_piped() if args.stdin else ""
        prompt = build_prompt(args.question, read_files(args.file), piped)
    except (ValueError, OSError) as e:
        print(f"入力の誤り: {e}", file=sys.stderr)
        return EXIT_BAD_INPUT

    # エフォートと作業名は ClaudeCodeClient が環境変数から読む
    os.environ["CLAUDECODE_EFFORT"] = args.effort
    os.environ["CLAUDECODE_USAGE_TAG"] = args.tag
    try:
        resp = asyncio.run(ask(prompt, args.model, args.bridge_url, args.timeout))
    except LLMRefusalError as e:
        print(f"Claude が拒否しました: {e}", file=sys.stderr)
        return EXIT_REFUSED
    except LLMError as e:
        print(f"失敗: {e}", file=sys.stderr)
        return EXIT_FAILED
    if not resp.text.strip():
        print("失敗: 回答が空です", file=sys.stderr)
        return EXIT_FAILED
    print(resp.text)
    if args.out:
        args.out.write_text(resp.text, encoding="utf-8")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
