"""ACH 累計集計の整合検査 (C5) の純関数と shadow の記録。合成例は 1d の型に対応。"""

from __future__ import annotations

from typing import Any

import pytest

from src.assessment import ach_count_shadow as shadow
from src.synthesis.grounded.ach_invariants import (
    KIND_DECREASE,
    KIND_EXCEEDS,
    KIND_LEADING_NOT_MAX,
    KIND_STATIONARY,
    KIND_UNKNOWN_HYPOTHESIS,
    check_ach_counts,
)

PRIOR = [
    {"hypothesis": "a", "consistent": 2, "inconsistent": 2},
    {"hypothesis": "b", "consistent": 1, "inconsistent": 0},
]


def _kinds(*args: Any) -> dict[str, int]:
    return {v.kind: v.count for v in check_ach_counts(*args)}


def test_clean_update_has_no_violation() -> None:
    assert _kinds(PRIOR, [("a", 3, 2), ("b", 1, 0)], ["supports"], "a") == {}


def test_decrease_detected() -> None:
    assert _kinds(PRIOR, [("a", 1, 2), ("b", 1, 0)], ["supports"], "b") == {KIND_DECREASE: 1}


def test_stationary_with_directional_evidence_detected_but_neutral_is_ok() -> None:
    same = [("a", 2, 2), ("b", 1, 0)]
    assert _kinds(PRIOR, same, ["contradicts", "neutral"], "b") == {KIND_STATIONARY: 1}
    assert _kinds(PRIOR, same, ["neutral"], "b") == {}


def test_increment_exceeds_evidence_count() -> None:
    prior = [{"hypothesis": "reporting_artifact", "consistent": 2, "inconsistent": 2}]
    new = [("reporting_artifact", 7, 4)]
    got = _kinds(prior, new, ["supports"] * 6, "reporting_artifact")
    assert got == {KIND_EXCEEDS: 1}


def test_unknown_hypothesis_nonzero_but_zero_is_ok() -> None:
    assert _kinds(PRIOR, [("a", 2, 2), ("b", 1, 0), ("z", 1, 2)], [], "b") == {
        KIND_UNKNOWN_HYPOTHESIS: 1
    }
    assert _kinds(PRIOR, [("a", 2, 2), ("b", 1, 0), ("z", 0, 0)], [], "b") == {}


def test_leading_not_max_detected() -> None:
    assert _kinds(PRIOR, [("a", 2, 2), ("b", 1, 0)], [], "a") == {KIND_LEADING_NOT_MAX: 1}


def test_empty_prior_only_checks_leading() -> None:
    assert _kinds([], [("a", 5, 0), ("b", 1, 0)], ["supports"], "a") == {}
    assert _kinds([], [("a", 0, 1), ("b", 1, 0)], [], "a") == {KIND_LEADING_NOT_MAX: 1}


def test_prior_with_garbage_values_does_not_raise() -> None:
    prior: list[dict[str, object]] = [{"hypothesis": "a", "consistent": "x", "inconsistent": None}]
    assert _kinds(prior, [("a", 0, 0)], [], "a") == {}


class _H:
    def __init__(self, h: str, c: int, i: int) -> None:
        self.hypothesis, self.consistent, self.inconsistent = h, c, i


class _E:
    def __init__(self, p: str) -> None:
        self.polarity = p


class _A:
    hypotheses = [_H("a", 1, 2), _H("b", 1, 0)]
    evidence = [_E("supports")]
    leading_hypothesis = "a"


class _Inc:
    analysis = _A()


class _Prior:
    hypotheses = tuple(PRIOR)


def test_shadow_off_logs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(shadow.ACH_COUNT_INVARIANT_ENV, raising=False)
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(shadow._log, "info", lambda e, **kw: calls.append((e, kw)))
    shadow.record_ach_count_shadow(situation_id="s1", prior=_Prior(), inc=_Inc())  # type: ignore[arg-type]
    assert calls == []


def test_shadow_on_logs_kind_and_count_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(shadow.ACH_COUNT_INVARIANT_ENV, "shadow")
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(shadow._log, "info", lambda e, **kw: calls.append((e, kw)))
    shadow.record_ach_count_shadow(situation_id="s1", prior=_Prior(), inc=_Inc())  # type: ignore[arg-type]
    kinds = {kw["kind"] for _, kw in calls}
    assert kinds == {KIND_DECREASE, KIND_LEADING_NOT_MAX}
    assert all(e == "ach_count_invariant_shadow" for e, _ in calls)
    assert all(set(kw) == {"situation_id", "kind", "count"} for _, kw in calls)


def test_event_is_in_shadow_allowlist() -> None:
    from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST

    assert shadow.EVENT_NAME in SHADOW_EVENT_ALLOWLIST
