# ruff: noqa: E501, RUF001, RUF002, RUF003
"""s26 要約の教師の直し (overlay) の当て方 (data/mlx/s26_teacher/summary_fix_overlay.py)。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parents[2] / "data/mlx/s26_teacher/summary_fix_overlay.py"


def _module() -> Any:
    if not _PATH.exists():
        pytest.skip("data/mlx が無い (git 管理外)")
    spec = importlib.util.spec_from_file_location("summary_fix_overlay", _PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _row(user: str, out: dict[str, Any]) -> dict[str, Any]:
    return {
        "messages": [
            {"role": "user", "content": user},
            {"role": "assistant", "content": json.dumps(out, ensure_ascii=False)},
        ],
        "meta": {"origin": "rewrite"},
    }


OLD = {
    "importance": "low",
    "summary": "要約。",
    "analyst_note": "要約の言い直し。",
    "remediation": None,
}
NEW = {**OLD, "analyst_note": None}


def _fix(user: str) -> dict[str, Any]:
    return {
        "key": _sha(user),
        "old_assistant_sha256": _sha(json.dumps(OLD, ensure_ascii=False)),
        "assistant": json.dumps(NEW, ensure_ascii=False),
        "old_fields": {"analyst_note": OLD["analyst_note"]},
        "fix": {"changed_fields": ["analyst_note"], "round": 1},
    }


@pytest.mark.unit
def test_applies_when_output_unchanged() -> None:
    m = _module()
    out, stats = m.apply_overlay([_row("u1", OLD)], {_sha("u1"): _fix("u1")})
    assert json.loads(out[0]["messages"][-1]["content"]) == NEW
    assert stats["applied"] == 1
    assert out[0]["meta"]["output_fix"]["round"] == 1


@pytest.mark.unit
def test_fieldwise_keeps_other_upstream_changes() -> None:
    m = _module()
    upstream = {**OLD, "importance": "medium"}  # 付け直しで別の欄が変わった
    out, stats = m.apply_overlay([_row("u1", upstream)], {_sha("u1"): _fix("u1")})
    assert json.loads(out[0]["messages"][-1]["content"]) == {**NEW, "importance": "medium"}
    assert stats["applied_fieldwise"] == 1


@pytest.mark.unit
def test_source_already_patched_counts_fieldwise() -> None:
    m = _module()
    out, stats = m.apply_overlay(
        [_row("u1", {**NEW, "importance": "high"})], {_sha("u1"): _fix("u1")}
    )
    assert json.loads(out[0]["messages"][-1]["content"])["analyst_note"] is None
    assert stats["applied_fieldwise"] == 1


@pytest.mark.unit
def test_stale_when_fixed_field_changed_otherwise() -> None:
    m = _module()
    other = {**OLD, "analyst_note": "別の教師の文。"}
    rows = [_row("u1", other)]
    out, stats = m.apply_overlay(rows, {_sha("u1"): _fix("u1")})
    assert out[0] is rows[0]
    assert stats["stale (出力が変わっている、当てない)"] == 1


@pytest.mark.unit
def test_flag_off_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    m = _module()
    monkeypatch.setenv(m.ENV, "0")
    train = [_row("u1", OLD)]
    stats: Counter[str] = Counter()
    t2, v2 = m.apply_to_split(train, [], stats)
    assert t2 is train and v2 == []


@pytest.mark.unit
def test_duplicate_key_rejected(tmp_path: Path) -> None:
    m = _module()
    p = tmp_path / "o.jsonl"
    line = json.dumps(_fix("u1"), ensure_ascii=False)
    p.write_text(line + "\n" + line + "\n", "utf-8")
    with pytest.raises(ValueError):
        m.load_overlay(p)


@pytest.mark.unit
def test_drop_entry_removes_row_with_reason() -> None:
    m = _module()
    f = {**_fix("u1"), "drop": True, "drop_reason": "直しても通らない繰り返し"}
    rows = [_row("u1", OLD), _row("u2", OLD)]
    out, stats = m.apply_overlay(rows, {_sha("u1"): f})
    assert len(out) == 1 and out[0] is rows[1]
    assert stats["dropped (直しても通らない繰り返し)"] == 1


@pytest.mark.unit
def test_drop_entry_also_matches_patched_source() -> None:
    m = _module()
    f = {**_fix("u1"), "drop": True, "drop_reason": "x"}
    out, stats = m.apply_overlay([_row("u1", {**NEW, "importance": "high"})], {_sha("u1"): f})
    assert out == [] and stats["dropped (x)"] == 1
