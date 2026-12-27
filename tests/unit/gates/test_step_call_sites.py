"""model_tiers.Step の全列挙子に呼出元があるか検査する関門 (M11 / RP-12)。"""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_MODEL_TIERS_PATH = _REPO_ROOT / "src" / "tools" / "model_tiers.py"
_ALLOW_FILE = Path(__file__).resolve().parent / "allow" / "step_call_sites.txt"
_EXCLUDED_FILES = frozenset({"src/tools/model_tiers.py", "src/tools/task_prefix.py"})


def _load_allowlist() -> dict[str, str]:
    entries: dict[str, str] = {}
    if not _ALLOW_FILE.exists():
        return entries
    for lineno, raw in enumerate(_ALLOW_FILE.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        assert "#" in line, f"{_ALLOW_FILE.name}:{lineno} には `# 理由` が必須です: {raw!r}"
        key, reason = line.split("#", 1)
        key = key.strip()
        assert reason.strip(), f"{_ALLOW_FILE.name}:{lineno} の理由が空です"
        entries[key] = reason.strip()
    return entries


def _step_members() -> list[str]:
    tree = ast.parse(_MODEL_TIERS_PATH.read_text(encoding="utf-8"))
    members: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Step":
            for item in node.body:
                if isinstance(item, ast.Assign):
                    for target in item.targets:
                        if isinstance(target, ast.Name) and not target.id.startswith("_"):
                            members.append(target.id)
    assert members, "Step 列挙子が見つかりません"
    return members


def _step_aliases(tree: ast.Module) -> set[str]:
    aliases: set[str] = {"Step"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "src.tools.model_tiers":
            for alias in node.names:
                if alias.name == "Step":
                    aliases.add(alias.asname or alias.name)
    return aliases


def test_every_step_has_a_call_site() -> None:
    """Step の全列挙子が model_tiers.py / task_prefix.py 以外の src/ から参照されていること。"""
    allowlist = _load_allowlist()
    members = _step_members()

    used: set[str] = set()
    for py_path in (_REPO_ROOT / "src").rglob("*.py"):
        rel = py_path.relative_to(_REPO_ROOT).as_posix()
        if rel in _EXCLUDED_FILES:
            continue
        tree = ast.parse(py_path.read_text(encoding="utf-8"))
        aliases = _step_aliases(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id in aliases
            ):
                used.add(node.attr)

    unreferenced = [m for m in members if m not in used]
    unexpected = [m for m in unreferenced if m not in allowlist]
    assert not unexpected, (
        "呼出元の無い Step 列挙子があります "
        "(削除するか、理由と消す期日を allow/step_call_sites.txt に記載):\n"
        + "\n".join(f"  Step.{m}" for m in unexpected)
    )

    unused = sorted(k for k in allowlist if k not in unreferenced)
    assert not unused, f"{_ALLOW_FILE.name} に使われていない例外があります: {unused}"
