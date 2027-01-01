"""追跡中の scripts/**/*.py の src.* import 先が実在するか検査する関門 (M11 / RP-12)。"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ALLOW_FILE = Path(__file__).resolve().parent / "allow" / "script_imports.txt"


def _tracked_scripts() -> list[Path]:
    out = subprocess.check_output(
        ["git", "ls-files", "scripts/*.py", "scripts/**/*.py"],
        cwd=_REPO_ROOT,
        text=True,
    )
    return sorted(
        _REPO_ROOT / line
        for line in out.splitlines()
        if line.strip().endswith(".py") and not line.strip().startswith("scripts/archive/")
    )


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


def _module_file(module: str) -> Path | None:
    parts = module.split(".")
    base = _REPO_ROOT.joinpath(*parts)
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    if (base / "__init__.py").is_file():
        return base / "__init__.py"
    return None


def _defined_names(py_path: Path, cache: dict[Path, set[str]], visiting: set[Path]) -> set[str]:
    if py_path in cache:
        return cache[py_path]
    if py_path in visiting:
        return set()
    visiting.add(py_path)
    tree = ast.parse(py_path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
                elif isinstance(target, (ast.Tuple, ast.List)):
                    for elt in target.elts:
                        if isinstance(elt, ast.Name):
                            names.add(elt.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*" and node.module:
                    sub = _module_file(node.module)
                    if sub is not None:
                        names |= _defined_names(sub, cache, visiting)
                else:
                    names.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
    if py_path.name == "__init__.py":
        for child in py_path.parent.iterdir():
            if child.suffix == ".py" and child.name != "__init__.py":
                names.add(child.stem)
            elif child.is_dir() and (child / "__init__.py").is_file():
                names.add(child.name)
    visiting.discard(py_path)
    cache[py_path] = names
    return names


def test_scripts_import_only_existing_names() -> None:
    """scripts/**/*.py の `from src.x import y` / `import src.x` が全て実在すること。"""
    allowlist = _load_allowlist()
    cache: dict[Path, set[str]] = {}
    broken: set[str] = set()

    for sc_path in _tracked_scripts():
        rel = sc_path.relative_to(_REPO_ROOT).as_posix()
        tree = ast.parse(sc_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("src"):
                mf = _module_file(node.module)
                if mf is None:
                    broken.add(f"{rel}:{node.module}")
                    continue
                defined = _defined_names(mf, cache, set())
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    if (
                        alias.name not in defined
                        and _module_file(f"{node.module}.{alias.name}") is None
                    ):
                        # サブモジュール `from src.pkg import submod` でもない未定義記号
                        broken.add(f"{rel}:{node.module}.{alias.name}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("src") and _module_file(alias.name) is None:
                        broken.add(f"{rel}:{alias.name}")

    unexpected = sorted(item for item in broken if item not in allowlist)
    assert not unexpected, (
        "存在しない src モジュール/記号を import するスクリプトがあります "
        "(スクリプトを直すか、移動前の旧実験のみ allow/script_imports.txt に理由と期日を記載):\n"
        + "\n".join(f"  {u}" for u in unexpected)
    )

    unused = sorted(item for item in allowlist if item not in broken)
    assert not unused, f"{_ALLOW_FILE.name} に使われていない例外があります: {unused}"


def test_shell_scripts_guard_direct_db_access_with_container() -> None:
    """R5: scripts/*.sh の DB 直接参照時は docker exec kuebiko を優先すること。"""
    import re

    db_symbols = re.compile(
        r"\b(?:src\.storage|config_store|RunHistoryRepository|bump_public_purge_epoch)\b"
    )
    out = subprocess.check_output(
        ["git", "ls-files", "scripts/*.sh", "scripts/**/*.sh"],
        cwd=_REPO_ROOT,
        text=True,
    )
    violations: list[str] = []
    for line in out.splitlines():
        rel = line.strip()
        if not rel.endswith(".sh") or rel.startswith("scripts/archive/"):
            continue
        text = (_REPO_ROOT / rel).read_text(encoding="utf-8")
        if db_symbols.search(text) and "docker exec" not in text:
            violations.append(rel)
    assert not violations, (
        "ホスト側 .sh から DB 層を直接参照すると DATABASE_URL 未設定で SQLite 空 DB に落ちます。"
        "稼働中コンテナでは `docker exec kuebiko` を優先してください: " + ", ".join(violations)
    )
