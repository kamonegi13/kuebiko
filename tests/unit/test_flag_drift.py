from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from src.ops.flag_drift import (
    FlagEntry,
    build_flag_drift_line,
    build_flag_findings,
    find_contradictions,
    find_overdue,
    find_value_drift,
    format_line,
    load_registry,
)

_YAML = """
excluded: []
flags:
  - {name: A, state: final, decide_by: null, code_default: '1', prod_expected: '1'}
  - name: B
    state: shadow
    decide_by: '2026-12-04'
    code_default: shadow
    prod_expected: shadow
    judge_cmd: 'manual: B'
  - name: C
    state: judging
    decide_by: '2026-11-01'
    code_default: ''
    prod_expected: null
    judge_cmd: 'manual: C'
"""


def _entries() -> tuple[FlagEntry, ...]:
    return (
        FlagEntry("A", "final", None, "1", code_default="1"),
        FlagEntry("B", "shadow", date(2026, 12, 4), "shadow", code_default="shadow"),
        FlagEntry("C", "judging", date(2026, 11, 1), None, code_default=""),
    )


def test_value_drift_lists_flags_whose_env_differs_from_prod_expected() -> None:
    assert find_value_drift(_entries(), {"A": "0", "B": "shadow"}) == ["A"]


def test_unset_and_blank_use_code_default() -> None:
    entries = (
        FlagEntry("UA", "final", None, "", code_default=""),
        FlagEntry("OPT", "final", None, "1", code_default="1"),
    )
    assert find_value_drift(entries, {}) == []
    assert find_value_drift(entries, {"UA": "", "OPT": "   "}) == []
    assert find_value_drift(entries, {"UA": "", "OPT": "0"}) == ["OPT"]


def test_overdue_only_for_pending_states_past_decide_by() -> None:
    assert find_overdue(_entries(), today=date(2026, 12, 5)) == ["C", "B"]
    assert find_overdue(_entries(), today=date(2026, 11, 27)) == ["C"]


def test_format_line_without_findings() -> None:
    assert format_line([], []) == "旗: 乖離なし"


def test_line_lists_every_value_drift() -> None:
    """FL-05: ずれの旗は 5 件で切らず全件表示し、超過は古い順に 5 件 + 残り件数。"""
    names = [f"F{i}" for i in range(7)]
    line = format_line(names, ["Z"])
    assert line.startswith("⚠️")
    for n in names:
        assert n in line
    assert "…他" not in line
    assert "判定期日超過 1 件 (Z)" in line

    many_overdue = [f"O{i}" for i in range(7)]
    line2 = format_line([], many_overdue)
    assert "…他 2 件" in line2


def test_overridden_pending_flag_is_reported() -> None:
    """FL-07 / M1: overridden_by 条件が成立した shadow/judging 旗は矛盾として報告する。"""
    entries = (
        FlagEntry("PARENT", "final", None, "1", code_default="1"),
        FlagEntry(
            "CHILD_PENDING",
            "shadow",
            date(2027, 1, 15),
            "shadow",
            code_default="shadow",
            overridden_by=("PARENT=1",),
        ),
        FlagEntry(
            "CHILD_FINAL",
            "final",
            None,
            "shadow",
            code_default="shadow",
            overridden_by=("PARENT=1",),
        ),
    )
    assert find_contradictions(entries, {"PARENT": "1"}) == [
        ("CHILD_PENDING", "overridden_by PARENT=1")
    ]
    assert find_contradictions(entries, {"PARENT": "0"}) == []


def test_requires_contradiction_is_reported() -> None:
    entries = (
        FlagEntry("BASE", "final", None, "1", code_default="1"),
        FlagEntry("SUB", "final", None, "1", code_default="1", requires=("BASE=1",)),
    )
    assert find_contradictions(entries, {"BASE": "1", "SUB": "1"}) == []
    assert find_contradictions(entries, {"BASE": "0", "SUB": "1"}) == [("SUB", "requires BASE=1")]


def test_build_line_reads_registry_file(tmp_path: Path) -> None:
    path = tmp_path / "flags.yaml"
    path.write_text(_YAML, encoding="utf-8")
    assert len(load_registry(path)) == 3
    line = build_flag_drift_line(
        now=datetime(2026, 12, 5, tzinfo=UTC), environ={"A": "1", "B": "x"}, path=path
    )
    assert line is not None
    assert "ずれ 1 件 (B)" in line and "期日超過 2 件 (C, B)" in line


def test_build_line_returns_none_when_registry_is_broken(tmp_path: Path) -> None:
    assert build_flag_drift_line(path=tmp_path / "missing.yaml") is None


def test_findings_per_flag(tmp_path: Path) -> None:
    """JB-15 / M1: 旗ごとの drift / overdue / contradiction を Finding で返す。"""
    from src.storage.run_history import RunHistoryRepository

    yaml_text = (
        _YAML
        + "  - {name: D, state: shadow, decide_by: '2027-01-15', code_default: shadow,"
        + " prod_expected: shadow, overridden_by: ['A=1']}\n"
    )
    reg = tmp_path / "flags.yaml"
    reg.write_text(yaml_text, encoding="utf-8")
    repo = RunHistoryRepository(db_path=tmp_path / "flag_findings.db")

    now = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    findings = build_flag_findings(repo, now, environ={"A": "1", "B": "x"}, path=reg)
    by_key = {f.key: f for f in findings}
    assert "flags.drift:B" in by_key
    assert by_key["flags.drift:B"].detail == {"expected": "shadow", "actual": "x"}
    assert "flags.overdue:B" in by_key
    assert by_key["flags.overdue:B"].detail == {
        "decide_by": "2026-12-04",
        "days": 6,
        "judge_cmd": "manual: B",
    }
    assert "flags.overdue:C" in by_key
    assert "flags.contradiction:D" in by_key
    assert by_key["flags.contradiction:D"].severity == "info"
    assert by_key["flags.contradiction:D"].detail == {"condition": "overridden_by A=1"}
