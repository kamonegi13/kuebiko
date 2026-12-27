"""runtime flag registry (config/runtime_flags.yaml) と src/・docker-compose.yml の整合。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from src.tools.flag_scan import scan_flags, scan_source

ROOT = Path(__file__).resolve().parents[2]
_STATES = {"final", "shadow", "off", "judging"}
_PENDING = {"shadow", "judging"}
_COMPOSE_RE = re.compile(r"\$\{[^:}]+:?-(.*)\}")


@pytest.fixture(scope="module")
def registry() -> dict[str, Any]:
    data = yaml.safe_load((ROOT / "config" / "runtime_flags.yaml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


@pytest.fixture(scope="module")
def src_flags() -> set[str]:
    return scan_flags(ROOT / "src")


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
    # Arrange
    source = (
        'import os\nFOO_ENV = "FOO"\nA = os.environ.get("A", "0")\n'
        'B = os.getenv("B")\nC = os.environ["C"]\nD = os.environ.get(FOO_ENV)\n'
    )

    # Act
    names = scan_source(source)

    # Assert
    assert names == {"A", "B", "C", "FOO"}


def test_every_flag_in_src_is_registered_or_excluded(
    registry: dict[str, Any], src_flags: set[str]
) -> None:
    known = {f["name"] for f in registry["flags"]} | set(registry["excluded"])
    assert sorted(src_flags - known) == []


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
        if f["compose_default"] != compose_env.get(f["name"])
    ]
    assert mismatches == []


def test_states_are_valid_and_pending_entries_have_decide_by(registry: dict[str, Any]) -> None:
    bad_state = [f["name"] for f in registry["flags"] if f["state"] not in _STATES]
    no_date = [
        f["name"] for f in registry["flags"] if f["state"] in _PENDING and not f["decide_by"]
    ]
    assert bad_state == []
    assert no_date == []


def test_prod_expected_set_when_compose_default_set(registry: dict[str, Any]) -> None:
    """FL-05: compose_default が設定された旗は prod_expected も null にしない。"""
    missing = [
        f["name"]
        for f in registry["flags"]
        if f.get("compose_default") is not None and f.get("prod_expected") is None
    ]
    assert missing == []
