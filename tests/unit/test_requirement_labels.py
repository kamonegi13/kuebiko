"""利用者に見える収集要求 (SIR) 文字列に PIR が混ざらないことを固定する (SF-17)。"""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]

# SF-17 で SIR 表記へ統一した Python ファイル群。
_SIR_SURFACE_FILES: tuple[str, ...] = (
    "src/digest/pir_daily_focus.py",
    "src/digest/discord_brief.py",
    "src/synthesis/discord.py",
    "src/pipeline/runners.py",
    "src/forecast/burst.py",
    "src/ui/api/pir.py",
    "src/ui/api/spotlight.py",
    "src/ui/api/config_history.py",
    "src/ui/api/product_routing.py",
    "src/ui/api/model_tiers.py",
    "src/ui/services/file_catalog.py",
    "src/ui/services/actor_threat.py",
    "src/ui/services/fill_rate_audit.py",
)

# 常設の問い (PIR ブリーフ) や LLM 指示文・環境変数など意図的に PIR を残す対象外。
ALLOW: dict[str, tuple[str, ...]] = {
    "src/digest/pir_brief.py": ("PIR ブリーフ",),
    "src/digest/discord_brief.py": ("PIR ブリーフ",),
    "src/pir/llm_judge.py": ("PIR ",),
}


def _collect_docstrings(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        ):
            ids.add(id(node.body[0].value))
    return ids


def _collect_log_string_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in ("_log", "logger")
        ):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    ids.add(id(sub))
    return ids


def test_sir_surfaces_do_not_say_pir() -> None:
    """表の Python ファイルの文字列定数 (docstring・log を除く) に 'PIR ' が無いこと。"""
    violations: list[str] = []
    for rel in _SIR_SURFACE_FILES:
        path = _REPO_ROOT / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        skip_ids = _collect_docstrings(tree) | _collect_log_string_ids(tree)
        allowed_substrings = ALLOW.get(rel, ())
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if id(node) in skip_ids:
                continue
            val = node.value
            if "PIR " not in val:
                continue
            if any(a in val for a in allowed_substrings):
                continue
            lineno = getattr(node, "lineno", 0)
            violations.append(f"{rel}:{lineno}: {val!r}")
    assert not violations, "SIR 向けの利用者表示に 'PIR ' が残っています:\n" + "\n".join(violations)
