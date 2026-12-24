"""s24_verdict の暴走・triage 部品の判定 (合成データ)。"""

import importlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

MLX = Path(__file__).resolve().parents[2] / "data" / "mlx"


def _write(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )


@pytest.fixture
def verdict(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("S24_EVAL_ROOT", str(tmp_path))
    monkeypatch.syspath_prepend(str(MLX))
    sys.modules.pop("s24_verdict", None)
    mod = importlib.import_module("s24_verdict")
    yield mod, tmp_path
    sys.modules.pop("s24_verdict", None)


def _runs(root: Path, label: str, n: int, bad: int) -> None:
    rows = [
        {
            "article_id": f"a{i}",
            "summary": "x" * (2100 if i < bad else 50),
            "mitre_techniques": [],
            "remediation": "",
        }
        for i in range(n)
    ]
    _write(root / "data/eval/runs" / f"runaway_{label}.jsonl", rows)


def test_runaway_wide_line_is_absolute_on_full_sample(verdict) -> None:  # type: ignore[no-untyped-def]
    mod, root = verdict
    _runs(root, "s23i_new", 300, 8)
    _runs(root, "s24_new", 300, 12)
    res = mod.part_runaway("s24_new", "s23i_new", None)
    assert res["run_wide"][0] == "fail"
    _runs(root, "s24_new", 300, 11)
    assert mod.part_runaway("s24_new", "s23i_new", None)["run_wide"][0] == "pass"


def test_runaway_error_row_counts_as_runaway(verdict) -> None:  # type: ignore[no-untyped-def]
    mod, _ = verdict
    assert mod.wide_flag({"article_id": "x", "_error": "TimeoutError"}) == 1
    assert mod.wide_flag({"article_id": "x", "summary": "短い", "bluf": "契約外"}) == 1
    assert mod.wide_flag({"article_id": "x", "summary": "短い"}) == 0


def test_half_split_is_deterministic_and_partitions(verdict) -> None:  # type: ignore[no-untyped-def]
    mod, _ = verdict
    keys = [f"id{i}|f" for i in range(200)]
    h0 = [k for k in keys if mod.in_half(k, 0)]
    h1 = [k for k in keys if mod.in_half(k, 1)]
    assert sorted(h0 + h1) == sorted(keys) and h0 and h1


def test_triage_counts_are_hard_lines(verdict) -> None:  # type: ignore[no-untyped-def]
    mod, root = verdict
    vec = {f"k{i}": 1 for i in range(140)} | {f"m{i}": 0 for i in range(5)}
    (root / "data/eval/s24").mkdir(parents=True)
    (root / "data/eval/s24/triage_scores.json").write_text(
        json.dumps({"s24_new": {"vector": vec, "heavy": 1, "high_to_low": 0, "ingest_miss": 0}}),
        encoding="utf-8",
    )
    res = mod.part_triage("s24_new", "s23i_new", None)
    assert res["triage_heavy"][0] == "fail" and res["triage_ingest"][0] == "pass"
