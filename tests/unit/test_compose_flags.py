"""docker-compose.yml の kuebiko / readonly 間で挙動の旗の受け渡しを固定する (FL-15)。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
_REQUIRED_READONLY_FLAGS = (
    "TRANSLATE_FIDELITY_GATE",
    "SOURCES_CONFIG_DB",
    "MODEL_TIERS_CONFIG_DB",
)


def _load_compose() -> dict[str, Any]:
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_readonly_receives_behaviour_flags() -> None:
    compose = _load_compose()
    full_env: dict[str, Any] = compose["services"]["kuebiko"]["environment"]
    ro_env: dict[str, Any] = compose["services"]["readonly"]["environment"]

    registry = yaml.safe_load((ROOT / "config" / "runtime_flags.yaml").read_text(encoding="utf-8"))
    shared = set(_REQUIRED_READONLY_FLAGS)
    ro_only: set[str] = set()
    for entry in registry.get("flags", []):
        pt = entry.get("passthrough")
        if pt is None:
            continue
        if "readonly" in pt and "kuebiko" in pt:
            shared.add(entry["name"])
        elif "readonly" in pt:
            ro_only.add(entry["name"])

    mismatches = [
        (name, full_env.get(name), ro_env.get(name))
        for name in sorted(shared)
        if name not in full_env or ro_env.get(name) != full_env.get(name)
    ]
    missing_ro_only = [name for name in sorted(ro_only) if name not in ro_env]
    assert mismatches == []
    assert missing_ro_only == []
