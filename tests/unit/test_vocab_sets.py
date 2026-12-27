"""M9(d) / AN-16 / AN-07: 注視国と CI 分野集合の単一定義を固定するテスト。"""

from __future__ import annotations

import ast
from pathlib import Path

import yaml

from src.cti.vocab_sets import (
    ADVERSARY_NATION_ORDER,
    ADVERSARY_NATIONS,
    CI_VICTIM_SECTORS,
    WATCHED_NATIONS,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_ROOT = _REPO_ROOT / "src"

_ALLOWED_NATION_LITERAL_FILES: frozenset[str] = frozenset(
    {
        "src/cti/vocab_sets.py",
        "src/tools/hostile_hosts.py",
        "src/assistant/tools.py",
        "src/ui/services/synthesis_by_nation.py",
    }
)


def test_ml_column_order_is_fixed() -> None:
    """detect_features.py の ML 列順と大文字集合の整合を固定する。"""
    assert ADVERSARY_NATION_ORDER == ("cn", "ru", "kp", "ir")
    assert frozenset({"cn", "ru", "kp", "ir"}) == ADVERSARY_NATIONS
    assert frozenset({"CN", "RU", "KP", "IR"}) == WATCHED_NATIONS


def test_ci_sectors_are_canonical() -> None:
    """CI_VICTIM_SECTORS の全値が config/cti/victim_sectors.yaml の canonical に実在する。"""
    raw = yaml.safe_load((_REPO_ROOT / "config/cti/victim_sectors.yaml").read_text("utf-8"))
    canonical = set((raw or {}).get("canonical", {}).keys())
    assert "critical_infra" in CI_VICTIM_SECTORS
    assert "transportation" not in CI_VICTIM_SECTORS
    unknown = set(CI_VICTIM_SECTORS) - canonical
    assert not unknown, f"victim_sectors.yaml の canonical に無い値: {sorted(unknown)}"
    assert len(CI_VICTIM_SECTORS) == len(set(CI_VICTIM_SECTORS))


def _string_collection_values(node: ast.AST) -> frozenset[str] | None:
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        if not node.elts:
            return None
        vals: list[str] = []
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                vals.append(elt.value.lower())
            else:
                return None
        return frozenset(vals)
    return None


def test_no_other_adversary_nation_literal() -> None:
    """敵性 4 か国だけのリテラル集合が許可ファイル以外に重複定義されていない。"""
    violations: list[str] = []
    for py_path in sorted(_SRC_ROOT.rglob("*.py")):
        rel = py_path.relative_to(_REPO_ROOT).as_posix()
        if rel in _ALLOWED_NATION_LITERAL_FILES:
            continue
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            vals = _string_collection_values(node)
            if vals == ADVERSARY_NATIONS:
                lineno = getattr(node, "lineno", 0)
                violations.append(f"{rel}:{lineno}")
    assert not violations, "注視国 4 値のリテラルが vocab_sets.py 以外にあります:\n" + "\n".join(
        violations
    )
