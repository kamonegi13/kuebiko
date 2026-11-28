"""2 段の cos の窓の候補 (0.60・72h / 0.70・14 日)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np

from src.eventnews.cos_window import cos_window_pairs

T0 = datetime(2026, 11, 20, tzinfo=UTC)


def _vec(cos: float) -> np.ndarray:
    return np.array([cos, float(np.sqrt(1 - cos * cos))], dtype=np.float32)


def test_two_stages() -> None:
    vectors = {
        "n": np.array([1.0, 0.0], dtype=np.float32),
        "near65_2d": _vec(0.65),
        "near65_5d": _vec(0.65),
        "near75_10d": _vec(0.75),
        "near75_20d": _vec(0.75),
        "far": _vec(0.3),
    }
    ts = {
        "n": T0,
        "near65_2d": T0 - timedelta(days=2),
        "near65_5d": T0 - timedelta(days=5),
        "near75_10d": T0 - timedelta(days=10),
        "near75_20d": T0 - timedelta(days=20),
        "far": T0,
    }
    got = cos_window_pairs(sorted(vectors), vectors, ts, {"n"})
    assert got == {("n", "near65_2d"), ("n", "near75_10d")}


def test_only_pairs_touching_recent_and_missing_vectors_skipped() -> None:
    vectors = {"a": _vec(0.99), "b": _vec(0.99)}
    ts = {"a": T0, "b": T0, "c": T0}
    assert cos_window_pairs(["a", "b", "c"], vectors, ts, set()) == set()
    assert cos_window_pairs(["a", "b", "c"], vectors, ts, {"c"}) == set()
    assert cos_window_pairs(["a", "b", "c"], vectors, ts, {"b"}) == {("a", "b")}
