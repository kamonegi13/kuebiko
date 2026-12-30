"""WF-1-05a: MONITORED_BUDGET_STEPS 全 10 ステップの budget_scope 計測接続テスト。"""

from __future__ import annotations

import ast
from pathlib import Path

from src.ops.monitors.prompt_budget import MONITORED_BUDGET_STEPS
from src.tools.provenance import measure_prompt_budget

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _wired_budget_steps() -> set[str]:
    """src/ 全体から measure_prompt_budget("<step>", ...) 呼出を AST 収集する。"""
    found: set[str] = set()
    for path in sorted((_REPO_ROOT / "src").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "measure_prompt_budget"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                found.add(node.args[0].value)
    return found


def test_all_monitored_budget_steps_are_wired() -> None:
    wired = _wired_budget_steps()
    missing = set(MONITORED_BUDGET_STEPS) - wired
    assert not missing, f"budget_scope 未接続の監視ステップ: {sorted(missing)}"


def test_measure_prompt_budget_computes_omitted_safely() -> None:
    b = measure_prompt_budget(
        "event_news", 4000, total_items=12, included_items=8, original_chars=9000, truncated_items=2
    )
    assert b.step == "event_news"
    assert b.omitted_items == 4
    assert b.original_chars == 9000
    assert b.emitted_chars == 4000
    assert b.truncated_items == 2
