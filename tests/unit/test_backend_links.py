"""Python 側の /app/... リンクが routes.canonical.json の正の経路にあることを固定する (SF-08)。"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_CANONICAL_PATH = _REPO / "frontend" / "src" / "routes.canonical.json"

# コンテナ内のファイルパス・静的資産・SPA キャッチオール・認証プレフィックスは画面リンクではない
_NON_LINK_PREFIXES = (
    "/app/data",
    "/app/.env",
    "/app/scripts",
    "/app/assets",
    "/app/pwa",
    "/app/{path",
)


def _load_canonical() -> tuple[frozenset[str], tuple[re.Pattern[str], ...]]:
    data = json.loads(_CANONICAL_PATH.read_text(encoding="utf-8"))
    exact = frozenset(str(p) for p in data["exact"])
    patterns = tuple(re.compile(str(pat)) for pat in data["patterns"])
    return exact, patterns


def _is_canonical_path(
    url: str, exact: frozenset[str], patterns: tuple[re.Pattern[str], ...]
) -> bool:
    base = url.split("#", 1)[0].split("?", 1)[0].rstrip("/") or "/app"
    if base in exact:
        return True
    return any(p.match(base) for p in patterns)


def _iter_app_strings(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []

    class _Visitor(ast.NodeVisitor):
        def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
            parts: list[str] = []
            for v in node.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    parts.append(v.value)
                else:
                    parts.append("1")
            joined = "".join(parts)
            if joined.startswith("/app"):
                found.append((getattr(node, "lineno", 0), joined))
            # JoinedStr 内の断片 Constant を二重に検査しない

        def visit_Constant(self, node: ast.Constant) -> None:
            if isinstance(node.value, str) and node.value.startswith("/app"):
                found.append((getattr(node, "lineno", 0), node.value))

    _Visitor().visit(tree)
    return found


def test_app_links_in_python_are_canonical() -> None:
    exact, patterns = _load_canonical()
    failures: list[str] = []

    for py_file in sorted((_REPO / "src").rglob("*.py")):
        rel = py_file.relative_to(_REPO).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        # docstring は除外
        docstring_lines: set[int] = set()
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                docstring_lines.add(node.body[0].value.lineno)

        for lineno, raw in _iter_app_strings(tree):
            if lineno in docstring_lines:
                continue
            # HTML 文字列内の href="/app/..." 等ではなく単独文字列、または空白混じりの説明文を除外
            if " " in raw or "\n" in raw:
                continue
            if any(raw.startswith(pref) for pref in _NON_LINK_PREFIXES):
                continue
            if not _is_canonical_path(raw, exact, patterns):
                failures.append(f"{rel}:{lineno}: {raw!r} is not in routes.canonical.json")

    assert failures == [], "Non-canonical /app links in Python:\n" + "\n".join(failures)
