"""AN-05 (M9b): importance を読む全関数が分類台帳に載っていることを固定する AST テスト。"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

_WORD_RE = re.compile(r"\bimportance\b")
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_ROOT = _REPO_ROOT / "src"
_FIXTURE = _REPO_ROOT / "tests" / "fixtures" / "importance_consumers.yaml"

_ALLOWED_CATEGORIES = frozenset(
    {
        "cutoff:digest",
        "cutoff:focus",
        "cutoff:solo",
        "public",
        "search",
        "map",
        "retention:digest",
        "aggregate",
        "analysis_pool",
        "ml_feature",
        "routing",
        "safety_net",
        "grouping",
        "order",
        "display_pass",
        "display",
        "writer",
        "out_of_scope",
    }
)


def _body_without_docstring(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.stmt]:
    body = list(node.body)
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        return body[1:]
    return body


def _references_importance(nodes: list[ast.AST]) -> bool:
    for root in nodes:
        for n in ast.walk(root):
            if isinstance(n, ast.Name) and _WORD_RE.search(n.id):
                return True
            if isinstance(n, ast.Attribute) and _WORD_RE.search(n.attr):
                return True
            if isinstance(n, ast.keyword) and n.arg and _WORD_RE.search(n.arg):
                return True
            if isinstance(n, ast.arg) and _WORD_RE.search(n.arg):
                return True
            if (
                isinstance(n, ast.Constant)
                and isinstance(n.value, str)
                and _WORD_RE.search(n.value)
            ):
                return True
    return False


def _collect_importance_functions() -> set[str]:
    found: set[str] = set()
    for path in sorted(_SRC_ROOT.rglob("*.py")):
        rel = path.relative_to(_SRC_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                targets: list[ast.AST] = [node.args, *_body_without_docstring(node)]
                if _references_importance(targets):
                    found.add(f"{rel}::{node.name}")
    return found


def test_every_importance_reader_is_classified() -> None:
    """src/ で importance を参照する全関数が importance_consumers.yaml に分類済み。"""
    raw = yaml.safe_load(_FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    classified = {str(k): str(v) for k, v in raw.items()}

    invalid = {k: v for k, v in classified.items() if v not in _ALLOWED_CATEGORIES}
    assert not invalid, f"未知の分類カテゴリがあります: {invalid}"

    actual = _collect_importance_functions()
    unclassified = sorted(actual - set(classified))
    assert not unclassified, (
        "importance を参照する未分類の関数があります (tests/fixtures/importance_consumers.yaml に"
        f"追記し AN-05 切替対象か判定すること): {unclassified}"
    )
    stale = sorted(set(classified) - actual)
    assert not stale, (
        f"importance を参照しなくなった古い行が importance_consumers.yaml に残っています: {stale}"
    )
