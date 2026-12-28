"""s27 の関門 (data/mlx/s27_teacher/gate_branch) の manifest.provenance_allowed_multi。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

BRANCH = Path(__file__).resolve().parents[2] / "data/mlx/s27_teacher/gate_branch"
_GATE_SCRIPT = BRANCH / "sft_quality_gate.py"
if not _GATE_SCRIPT.exists():
    pytest.skip("needs local data/mlx/s27_teacher/gate_branch", allow_module_level=True)
sys.path.insert(0, str(BRANCH))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "training"))
_spec = importlib.util.spec_from_file_location("sft_quality_gate_s27_branch", _GATE_SCRIPT)
assert _spec and _spec.loader
gate = importlib.util.module_from_spec(_spec)
sys.modules["sft_quality_gate_s27_branch"] = gate
_spec.loader.exec_module(gate)


def _rows(tmp_path: Path, rubrics: list[str]) -> list[Any]:
    lines = []
    for i, rb in enumerate(rubrics):
        meta = {
            "teacher": "t",
            "effort": "m",
            "rubric": rb,
            "input_sha": f"x{i}",
            "task": "ioc_verify",
        }
        sysm = "[task: ioc_verify]\nx"
        lines.append(
            {
                "messages": [
                    {"role": "system", "content": sysm},
                    {"role": "user", "content": f"u{i}"},
                    {"role": "assistant", "content": "{}"},
                ],
                "meta": meta,
            }
        )
    (tmp_path / "train.jsonl").write_text("".join(json.dumps(r) + "\n" for r in lines))
    (tmp_path / "valid.jsonl").write_text("")
    return list(gate.load_rows(tmp_path))


def test_two_versions_fail_without_allow_list(tmp_path: Path) -> None:
    assert gate.check_provenance(_rows(tmp_path, ["a", "b"]), {}).violations == 1


def test_two_versions_pass_when_exactly_allowed(tmp_path: Path) -> None:
    m = {"provenance_allowed_multi": {"ioc_verify": ["a", "b"]}}
    assert gate.check_provenance(_rows(tmp_path, ["a", "b"]), m).violations == 0


def test_third_version_outside_allow_list_still_fails(tmp_path: Path) -> None:
    m = {"provenance_allowed_multi": {"ioc_verify": ["a", "b"]}}
    assert gate.check_provenance(_rows(tmp_path, ["a", "b", "c"]), m).violations == 1
