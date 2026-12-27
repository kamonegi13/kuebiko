"""src/ 配下が読む環境変数名の AST 走査 (runtime flag registry の検査用)。

拾うもの:
- ``os.environ.get("X")`` / ``os.getenv("X")`` / ``environ.get("X")`` / ``os.environ["X"]``
- 上記の引数がモジュール定数 (``FOO_ENV = "X"``) の Name のとき、その文字列
- ``*_ENV`` で終わるモジュール定数の文字列 (別の関数へ渡して読む型)
"""

from __future__ import annotations

import ast
from pathlib import Path

_ENV_CONST_SUFFIXES: tuple[str, ...] = ("_ENV", "_FLAG")


def _is_environ(node: ast.expr) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "environ"
    return isinstance(node, ast.Attribute) and node.attr == "environ"


def _is_env_call(node: ast.Call) -> bool:
    f = node.func
    if not isinstance(f, ast.Attribute):
        return False
    if f.attr == "getenv":
        return isinstance(f.value, ast.Name) and f.value.id == "os"
    return f.attr in {"get", "pop", "setdefault"} and _is_environ(f.value)


def _module_constants(tree: ast.Module) -> dict[str, str]:
    consts: dict[str, str] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            target, value = stmt.target, stmt.value
        else:
            continue
        if (
            isinstance(target, ast.Name)
            and isinstance(value, ast.Constant)
            and isinstance(value.value, str)
        ):
            consts[target.id] = value.value
    return consts


def _resolve(node: ast.expr, consts: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    return None


def scan_source(source: str) -> set[str]:
    """1 つのソース文字列が読む環境変数名の集合。"""
    tree = ast.parse(source)
    consts = _module_constants(tree)
    names = {v for k, v in consts.items() if k.endswith(_ENV_CONST_SUFFIXES)}
    for node in ast.walk(tree):
        arg: ast.expr | None = None
        if isinstance(node, ast.Call) and node.args:
            if _is_env_call(node) or (isinstance(node.func, ast.Name) and node.func.id == "_flag"):
                arg = node.args[0]
        elif isinstance(node, ast.Subscript) and _is_environ(node.value):
            arg = node.slice
        resolved = _resolve(arg, consts) if arg is not None else None
        if resolved:
            names.add(resolved)
    return names


def scan_flags(root: Path) -> set[str]:
    """``root`` 配下の全 .py が読む環境変数名の集合。"""
    names: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        names |= scan_source(path.read_text(encoding="utf-8"))
    return names
