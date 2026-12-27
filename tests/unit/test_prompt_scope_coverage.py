"""M8 / LM-13: すべての LLM 生成呼出が prompt_scope の内側にあることを固定する AST テスト。"""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_ROOT = _REPO_ROOT / "src"

# クライアント本体・透過ラッパ自身は委譲先なので対象外。
_CLIENT_WRAPPER_FILES: frozenset[str] = frozenset(
    {
        "src/tools/llm_client.py",
        "src/tools/anthropic_client.py",
        "src/tools/claude_code_client.py",
        "src/tools/openai_compat_client.py",
        "src/tools/llm_fallback.py",
        "src/tools/task_prefix.py",
        "src/tools/think_client.py",
        "src/tools/provenance_client.py",
    }
)

# 同じ束 3-1 内で廃止予定の 2 箇所 (W-3-1-08 / W-3-1-11 で除去)。
_PENDING_REMOVAL_ALLOWLIST: frozenset[str] = frozenset(
    {
        "src/synthesis/grounded/render.py",
        "src/cti/relevance_ml.py",
    }
)

_TARGET_METHODS: frozenset[str] = frozenset({"generate", "generate_structured"})


def _is_prompt_scope_call(node: ast.expr) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Name) and func.id == "prompt_scope":
        return True
    return isinstance(func, ast.Attribute) and func.attr == "prompt_scope"


def _with_enters_prompt_scope(node: ast.With | ast.AsyncWith) -> bool:
    return any(_is_prompt_scope_call(item.context_expr) for item in node.items)


def _find_unscoped_calls(tree: ast.AST) -> list[tuple[int, str]]:
    unscoped: list[tuple[int, str]] = []

    def _walk(node: ast.AST, in_scope: bool) -> None:
        if isinstance(node, (ast.With, ast.AsyncWith)):
            next_scope = in_scope or _with_enters_prompt_scope(node)
            for item in node.items:
                _walk(item, in_scope)
            for stmt in node.body:
                _walk(stmt, next_scope)
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            # ネスト関数の中は別フレームなので外側の with を引き継がない。
            for child in ast.iter_child_nodes(node):
                _walk(child, False)
            return
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _TARGET_METHODS
            and not in_scope
        ):
            unscoped.append((node.lineno, node.func.attr))
        for child in ast.iter_child_nodes(node):
            _walk(child, in_scope)

    _walk(tree, False)
    return unscoped


def test_every_generation_call_is_scoped() -> None:
    """src/ 配下の全 .generate() / .generate_structured() が prompt_scope 内にある。"""
    violations: list[str] = []
    for py_path in sorted(_SRC_ROOT.rglob("*.py")):
        rel = py_path.relative_to(_REPO_ROOT).as_posix()
        if rel in _CLIENT_WRAPPER_FILES or rel in _PENDING_REMOVAL_ALLOWLIST:
            continue
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=rel)
        for lineno, method in _find_unscoped_calls(tree):
            violations.append(f"{rel}:{lineno} ({method})")
    assert not violations, (
        "prompt_scope の外側で LLM 生成を呼んでいる箇所があります:\n" + "\n".join(violations)
    )
