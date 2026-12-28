"""scripts/content_audit_score.py のテスト (くり返す内容の監査)。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest


def _load_score() -> Any:
    script = Path(__file__).resolve().parents[2] / "scripts" / "content_audit_score.py"
    spec = importlib.util.spec_from_file_location("content_audit_score", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["content_audit_score"] = mod
    spec.loader.exec_module(mod)
    return mod


_mod = _load_score()
score_rows = _mod.score_rows
wilson_interval = _mod.wilson_interval


def test_unclear_is_excluded() -> None:
    """severity=unclear の対象は分母から除外される。"""
    rows = [
        {
            "group": "A",
            "id": "a1",
            "prompt_version": "v1",
            "error_no": "1",
            "severity": "major",
            "type": "wrong_entity",
        },
        {
            "group": "A",
            "id": "a2",
            "prompt_version": "v1",
            "error_no": "1",
            "severity": "minor",
            "type": "label",
        },
        {
            "group": "A",
            "id": "a3",
            "prompt_version": "v1",
            "error_no": "0",
            "severity": "",
            "type": "",
        },
        {
            "group": "A",
            "id": "a4",
            "prompt_version": "v1",
            "error_no": "1",
            "severity": "unclear",
            "type": "omission",
        },
    ]
    scores = score_rows(rows)
    assert len(scores) == 1
    s = scores[0]
    assert s.n_items == 3
    assert s.n_unclear == 1
    assert s.any_error_count == 2
    assert s.mid_plus_count == 1
    assert s.type_counts == {"label": 1, "wrong_entity": 1}


def test_wilson_interval() -> None:
    """Wilson 95% 信頼区間が既知値と境界条件を満たす。"""
    assert wilson_interval(0, 0) == (0.0, 0.0)

    lo, hi = wilson_interval(15, 30)
    assert lo == pytest.approx(0.3315, abs=0.002)
    assert hi == pytest.approx(0.6685, abs=0.002)

    lo0, hi0 = wilson_interval(0, 20)
    assert lo0 == 0.0
    assert 0.14 < hi0 < 0.18

    lo1, hi1 = wilson_interval(20, 20)
    assert 0.82 < lo1 < 0.86
    assert hi1 == 1.0
