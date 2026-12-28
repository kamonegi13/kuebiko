"""M13 内容の関門登録簿の不変条件テスト。"""

from __future__ import annotations

import ast
import importlib
import inspect
import re
from pathlib import Path
from typing import Any

import yaml

from src.content_gates.register import CHECKS
from src.content_gates.spec import CheckSpec

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FLAGS_PATH = _REPO_ROOT / "config/runtime_flags.yaml"
_LEXICAL_ALT_RE = re.compile(r"(?:[A-Za-z\u3040-\u9fff]{2,}\|){2,}[A-Za-z\u3040-\u9fff]{2,}")


def _import_dotted(ref: str) -> Any:
    mod_name, sep, attr_path = ref.partition(":")
    assert sep == ":", f"module:attr 形式ではありません: {ref!r}"
    obj: Any = importlib.import_module(mod_name)
    for part in attr_path.split("."):
        assert hasattr(obj, part), f"{ref!r} の属性 {part!r} が見つかりません"
        obj = getattr(obj, part)
    return obj


def _uses_lexical_list(spec: CheckSpec) -> bool:
    """checker が参照する定数に語の一覧 (単語列挙タプル・語選択正規表現) があるか。"""
    fn = _import_dotted(spec.checker)
    mod = inspect.getmodule(fn)
    if mod is None or not getattr(mod, "__file__", None):
        return False
    src_path = Path(str(mod.__file__))
    tree = ast.parse(src_path.read_text(encoding="utf-8"), filename=str(src_path))
    fn_node = next(
        (
            n
            for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn.__name__
        ),
        None,
    )
    if fn_node is None:
        return False
    defined_names: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for tgt in stmt.targets:
                if isinstance(tgt, ast.Name):
                    defined_names.add(tgt.id)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            defined_names.add(stmt.target.id)
    used_names = {n.id for n in ast.walk(fn_node) if isinstance(n, ast.Name)} & defined_names
    for name in used_names:
        val = getattr(mod, name, None)
        if isinstance(val, re.Pattern) and _LEXICAL_ALT_RE.search(val.pattern):
            return True
        if (
            isinstance(val, (tuple, frozenset, list))
            and len(val) >= 3
            and all(isinstance(x, str) and len(x) >= 2 for x in val)
        ):
            return True
    return False


def test_checker_and_where_are_importable() -> None:
    """全 CheckSpec の checker と where が import できる。"""
    for spec in CHECKS:
        assert _import_dotted(spec.checker) is not None
        assert _import_dotted(spec.where) is not None


def test_names_are_unique() -> None:
    """登録済み検査器の名前は重複しない。"""
    names = [s.name for s in CHECKS]
    assert len(names) == len(set(names))


def test_every_mode_env_is_in_runtime_flags() -> None:
    """mode_env を持つ検査器の旗はすべて config/runtime_flags.yaml に載る。"""
    raw = yaml.safe_load(_FLAGS_PATH.read_text(encoding="utf-8"))
    registered = {
        str(f["name"]) for f in raw.get("flags", []) if isinstance(f, dict) and "name" in f
    }
    for spec in CHECKS:
        if spec.mode_env is not None:
            assert spec.mode_env in registered, (
                f"{spec.name} の旗 {spec.mode_env} が runtime_flags.yaml にありません"
            )


def test_lexical_checks_state_why_closed() -> None:
    """正規表現の語一覧を持つ検査器は lexical に増えない理由を書く。"""
    for spec in CHECKS:
        if _uses_lexical_list(spec):
            assert spec.lexical.strip(), f"{spec.name} は語の一覧を使いますが lexical が空です"
