"""保存物の台帳 (config/data_registry.yaml / M10) の網羅・整合テスト。"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from src.ops.flag_drift import load_registry as load_flag_registry
from src.storage.data_registry import DEFAULT_PATH, load_data_registry

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DDL_FILES = (
    _REPO_ROOT / "src/storage/pg_schema.py",
    _REPO_ROOT / "src/storage/schema_sql.py",
    _REPO_ROOT / "src/storage/kb_schema.py",
    _REPO_ROOT / "src/storage/prompt_budget_schema.py",
    _REPO_ROOT / "src/storage/repo_base.py",
    _REPO_ROOT / "src/storage/config_store.py",
)
_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-z_][a-z0-9_]*)\s*\(",
    re.IGNORECASE,
)

# 静的参照データ・正解ラベルなど、src/ 内に writers を持たないことを許可する表
_NO_SRC_WRITER_ALLOWLIST: frozenset[str] = frozenset(
    {"geo_admin1", "geo_cities", "geo_orgs", "tuning_labels"}
)


def _ddl_table_names() -> set[str]:
    names: set[str] = set()
    for path in _DDL_FILES:
        text = path.read_text(encoding="utf-8")
        for m in _CREATE_TABLE_RE.finditer(text):
            names.add(m.group(1).lower())
    return names


def _ast_symbol_exists(spec: str) -> tuple[bool, str]:
    """``path.py::symbol`` または ``path.py::Class.attr`` を AST で検査する (import しない)。"""
    if "::" not in spec:
        return False, f"invalid format (missing '::'): {spec}"
    rel_path, sym = spec.split("::", 1)
    file_path = _REPO_ROOT / rel_path
    if not file_path.exists():
        return False, f"file not found: {rel_path}"
    tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))

    if "." in sym:
        cls_name, attr_name = sym.split(".", 1)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == cls_name:
                for member in node.body:
                    if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if member.name == attr_name:
                            return True, ""
                    elif isinstance(member, ast.Assign):
                        for tgt in member.targets:
                            if isinstance(tgt, ast.Name) and tgt.id == attr_name:
                                return True, ""
                    elif (
                        isinstance(member, ast.AnnAssign)
                        and isinstance(member.target, ast.Name)
                        and member.target.id == attr_name
                    ):
                        return True, ""
                return False, f"attribute {attr_name!r} not found on {cls_name} in {rel_path}"
        return False, f"class {cls_name!r} not found in {rel_path}"

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == sym:
                return True, ""
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == sym:
                    return True, ""
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == sym
        ):
            return True, ""
    return False, f"symbol {sym!r} not found in {rel_path}"


def test_every_ddl_table_is_registered() -> None:
    tables, _ = load_data_registry(_REPO_ROOT / DEFAULT_PATH)
    ddl_names = _ddl_table_names()
    missing = sorted(ddl_names - set(tables))
    assert not missing, f"DDL にあるが data_registry.yaml に未登録の表: {missing}"


def test_every_entry_has_complete_retention() -> None:
    tables, _ = load_data_registry(_REPO_ROOT / DEFAULT_PATH)
    bad: list[str] = []
    for name, entry in tables.items():
        r = entry.retention
        if r.purge == "registry" and (r.days is None or r.column is None):
            bad.append(f"{name}: purge=registry requires days and column")
        if r.purge == "none" and r.days is not None:
            bad.append(f"{name}: purge=none must have days=null")
    assert not bad, "\n".join(bad)


def test_every_registered_symbol_exists() -> None:
    tables, _ = load_data_registry(_REPO_ROOT / DEFAULT_PATH)
    errors: list[str] = []
    for name, entry in tables.items():
        for kind, syms in (
            ("writers", entry.writers),
            ("readers", entry.readers),
            ("monitors", entry.monitors),
        ):
            for spec in syms:
                ok, reason = _ast_symbol_exists(spec)
                if not ok:
                    errors.append(f"{name}.{kind}: {reason}")
    assert not errors, "台帳の記号が実コードに見つかりません:\n" + "\n".join(errors)


def test_keep_entries_have_writer_and_reader() -> None:
    tables, _ = load_data_registry(_REPO_ROOT / DEFAULT_PATH)
    errors: list[str] = []
    for name, entry in tables.items():
        if entry.purpose != "prod" or entry.disposition != "keep":
            continue
        if name in _NO_SRC_WRITER_ALLOWLIST:
            continue
        if not entry.writers:
            errors.append(f"{name}: prod+keep has empty writers")
        if not entry.readers:
            errors.append(f"{name}: prod+keep has empty readers")
    assert not errors, "\n".join(errors)


def test_linked_flags_are_registered_flags() -> None:
    tables, _ = load_data_registry(_REPO_ROOT / DEFAULT_PATH)
    flag_names = {f.name for f in load_flag_registry()}
    bad = [
        f"{name}: linked_flag={entry.linked_flag}"
        for name, entry in tables.items()
        if entry.linked_flag is not None and entry.linked_flag not in flag_names
    ]
    assert not bad, f"未登録の linked_flag: {bad}"


def test_fill_metric_tables_have_live_writers() -> None:
    """M10 / DA-04: fill_rate_audit.METRICS の参照表は keep/add_reader かつ src/ 書き手あり。"""
    from src.ui.services.fill_rate_audit import METRICS

    tables, _ = load_data_registry(_REPO_ROOT / DEFAULT_PATH)
    table_re = re.compile(r"\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_]*)\b", re.IGNORECASE)
    errors: list[str] = []
    for metric in METRICS:
        sql = f"{metric.condition} {metric.population or ''}"
        for tbl in sorted(set(table_re.findall(sql))):
            entry = tables.get(tbl)
            if entry is None:
                errors.append(f"{metric.key}: unregistered table {tbl}")
                continue
            if entry.disposition not in ("keep", "add_reader"):
                errors.append(f"{metric.key}: {tbl} disposition={entry.disposition}")
            if not any(w.startswith("src/") for w in entry.writers):
                errors.append(f"{metric.key}: {tbl} has no src/ writer")
    assert not errors, "\n".join(errors)
