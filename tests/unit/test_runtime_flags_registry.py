"""runtime flag registry (config/runtime_flags.yaml) と生成物・コードの整合 (M1)。"""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST
from src.prompts.registry import all_specs
from src.semantic_gates.registry import GATES
from src.tools.flag_scan import scan_flags, scan_source

ROOT = Path(__file__).resolve().parents[2]
_STATES = {"final", "shadow", "off", "judging"}
_PENDING = {"shadow", "judging"}
_COMPOSE_RE = re.compile(r"\$\{[^:}]+:?-(.*)\}")
_HELPER_CALL_NAMES = frozenset({"_flag", "_env_number", "_resolve_timeout_seconds"})


def _load_gen_module() -> Any:
    path = ROOT / "scripts" / "gen_compose_env.py"
    spec = importlib.util.spec_from_file_location("gen_compose_env", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _collect_code_flag_names(src_root: Path) -> set[str]:
    """src/ 配下の *_ENV / *_FLAG / ENV_* 定数・env.flag("X")・PromptSpec・GateSpec・旧 scan。"""
    names: set[str] = set(scan_flags(src_root))
    names.update(s.env_flag for s in all_specs())
    names.update(g.mode_env for g in GATES)

    for path in sorted(src_root.rglob("*.py")):
        if path.name == "env_registry.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        consts: dict[str, str] = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target, value = stmt.targets[0], stmt.value
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                target, value = stmt.target, stmt.value
            else:
                continue
            if (
                isinstance(target, ast.Name)
                and isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                consts[target.id] = value.value
                if target.id.endswith(("_ENV", "_FLAG")) or target.id.startswith("ENV_"):
                    names.add(value.value)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            first = node.args[0]
            resolved: str | None = None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                resolved = first.value
            elif isinstance(first, ast.Name):
                resolved = consts.get(first.id)
            if not resolved:
                continue
            fn = node.func
            if isinstance(fn, ast.Attribute) and fn.attr in {"flag", "is_set", "set_runtime"}:
                if isinstance(fn.value, ast.Name) and fn.value.id == "env":
                    names.add(resolved)
            elif isinstance(fn, ast.Name) and fn.id in _HELPER_CALL_NAMES:
                names.add(resolved)
    return names


@pytest.fixture(scope="module")
def registry() -> dict[str, Any]:
    data = yaml.safe_load((ROOT / "config" / "runtime_flags.yaml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


@pytest.fixture(scope="module")
def src_flags() -> set[str]:
    return _collect_code_flag_names(ROOT / "src")


@pytest.fixture(scope="module")
def compose_env() -> dict[str, str | None]:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    env = compose["services"]["kuebiko"]["environment"]
    out: dict[str, str | None] = {}
    for key, value in env.items():
        m = _COMPOSE_RE.fullmatch(str(value))
        if m:
            out[key] = m.group(1)
        elif re.fullmatch(r"\$\{[^}]+\}", str(value)):
            out[key] = None
        else:
            out[key] = str(value)
    return out


def test_scanner_reads_literals_and_env_constants() -> None:
    source = (
        'import os\nFOO_ENV = "FOO"\nA = os.environ.get("A", "0")\n'
        'B = os.getenv("B")\nC = os.environ["C"]\nD = os.environ.get(FOO_ENV)\n'
    )
    assert scan_source(source) == {"A", "B", "C", "FOO"}


def test_env_registry_is_generated() -> None:
    gen = _load_gen_module()
    assert gen.run(check=True, registry_only=True) == 0


def test_every_env_constant_is_registered(registry: dict[str, Any], src_flags: set[str]) -> None:
    known = {f["name"] for f in registry["flags"]} | set(registry["excluded"])
    prefixes = tuple(str(p)[:-1] for p in (registry.get("patterns") or []) if str(p).endswith("*"))
    missing = [
        name
        for name in sorted(src_flags)
        if name not in known and not any(name.startswith(p) for p in prefixes)
    ]
    assert missing == []


def test_no_stale_registry_entries(registry: dict[str, Any], src_flags: set[str]) -> None:
    registered = {f["name"] for f in registry["flags"]}
    assert sorted(registered - src_flags) == []


def test_registry_has_no_duplicates_or_excluded_overlap(registry: dict[str, Any]) -> None:
    names = [f["name"] for f in registry["flags"]]
    assert len(names) == len(set(names))
    assert set(names).isdisjoint(registry["excluded"])


def test_compose_default_matches_docker_compose(
    registry: dict[str, Any], compose_env: dict[str, str | None]
) -> None:
    mismatches = [
        (f["name"], f["compose_default"], compose_env.get(f["name"]))
        for f in registry["flags"]
        if f.get("compose_default") != compose_env.get(f["name"])
    ]
    assert mismatches == []


def test_states_are_valid_and_pending_entries_have_decide_by(registry: dict[str, Any]) -> None:
    bad_state = [f["name"] for f in registry["flags"] if f["state"] not in _STATES]
    no_date = [
        f["name"] for f in registry["flags"] if f["state"] in _PENDING and not f["decide_by"]
    ]
    assert bad_state == []
    assert no_date == []


def test_pending_flags_declare_evidence_and_judge(registry: dict[str, Any]) -> None:
    """shadow / judging は evidence_source と judge_cmd が必須。shadow_event は allowlist 必須。"""
    allow = set(SHADOW_EVENT_ALLOWLIST)
    missing_fields: list[str] = []
    bad_shadow: list[str] = []
    for f in registry["flags"]:
        if f["state"] not in _PENDING:
            continue
        ev = (f.get("evidence_source") or "").strip()
        jc = (f.get("judge_cmd") or "").strip()
        if not ev or not jc:
            missing_fields.append(f["name"])
            continue
        if ev.startswith("shadow_event:"):
            ev_name = ev.split(":", 1)[1].strip()
            if ev_name not in allow:
                bad_shadow.append(f"{f['name']}->{ev_name}")
    assert missing_fields == []
    assert bad_shadow == []


def test_prod_expected_set_when_compose_default_set(registry: dict[str, Any]) -> None:
    """FL-05: compose_default が設定された旗は prod_expected も null にしない。"""
    missing = [
        f["name"]
        for f in registry["flags"]
        if f.get("compose_default") is not None and f.get("prod_expected") is None
    ]
    assert missing == []
