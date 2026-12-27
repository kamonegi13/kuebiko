"""src/ 配下での生 os.environ / os.getenv 参照を禁じる関門テスト (M1 / FL-04)。"""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = _REPO_ROOT / "src"

_RAW_ENV_ALLOWED: frozenset[str] = frozenset({"src/tools/env.py"})
_SECRET_CALLERS_ALLOWED: frozenset[str] = frozenset(
    {
        "src/tools/env.py",
        "src/tools/channel_registry.py",
        "src/ui/api/channels.py",
        "src/tools/llm_endpoints.py",
    }
)


def _os_aliases(tree: ast.Module) -> set[str]:
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "os":
                    aliases.add(alias.asname or alias.name)
    return aliases


def test_no_raw_environ_under_src() -> None:
    """src/ で os.environ / os.getenv / from os import environ を使うのは src/tools/env.py のみ。"""
    violations: list[str] = []
    for path in sorted(_SRC_DIR.rglob("*.py")):
        rel = path.relative_to(_REPO_ROOT).as_posix()
        if rel in _RAW_ENV_ALLOWED:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        os_names = _os_aliases(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "os":
                for alias in node.names:
                    if alias.name in {"environ", "getenv"}:
                        violations.append(f"{rel}:{node.lineno}: from os import {alias.name}")
            elif (
                isinstance(node, ast.Attribute)
                and node.attr in {"environ", "getenv"}
                and isinstance(node.value, ast.Name)
                and node.value.id in os_names
            ):
                violations.append(f"{rel}:{node.lineno}: {node.value.id}.{node.attr}")
    assert violations == [], "src/ では src/tools/env.py 経由のみ許可:\n" + "\n".join(violations)


def test_secret_is_called_only_from_secret_modules() -> None:
    """env.secret() の呼び出し元は許可された 3 モジュールに限定されること。"""
    violations: list[str] = []
    for path in sorted(_SRC_DIR.rglob("*.py")):
        rel = path.relative_to(_REPO_ROOT).as_posix()
        if rel in _SECRET_CALLERS_ALLOWED:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        env_aliases: set[str] = set()
        direct_secret_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "src.tools":
                for alias in node.names:
                    if alias.name == "env":
                        env_aliases.add(alias.asname or alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module == "src.tools.env":
                for alias in node.names:
                    if alias.name == "secret":
                        direct_secret_names.add(alias.asname or alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "src.tools.env":
                        env_aliases.add(alias.asname or alias.name)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if (
                isinstance(fn, ast.Attribute)
                and fn.attr == "secret"
                and isinstance(fn.value, ast.Name)
                and fn.value.id in env_aliases
            ):
                violations.append(f"{rel}:{node.lineno}: {fn.value.id}.secret()")
            elif isinstance(fn, ast.Name) and fn.id in direct_secret_names:
                violations.append(f"{rel}:{node.lineno}: {fn.id}()")
    assert violations == [], (
        "env.secret() は channel_registry / ui/api/channels / llm_endpoints からのみ許可:\n"
        + "\n".join(violations)
    )
