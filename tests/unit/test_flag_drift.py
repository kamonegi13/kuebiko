from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from src.ops.flag_drift import (
    FlagEntry,
    build_flag_drift_line,
    find_overdue,
    find_value_drift,
    format_line,
    load_registry,
)

_YAML = """
excluded: []
flags:
  - {name: A, state: final, decide_by: null, prod_expected: '1'}
  - {name: B, state: shadow, decide_by: '2026-12-04', prod_expected: shadow}
  - {name: C, state: judging, decide_by: '2026-11-01', prod_expected: null}
"""


def _entries() -> tuple[FlagEntry, ...]:
    return (
        FlagEntry("A", "final", None, "1"),
        FlagEntry("B", "shadow", date(2026, 12, 4), "shadow"),
        FlagEntry("C", "judging", date(2026, 11, 1), None),
    )


def test_value_drift_lists_flags_whose_env_differs_from_prod_expected() -> None:
    assert find_value_drift(_entries(), {"A": "0", "B": "shadow"}) == ["A"]


def test_unset_env_matches_null_prod_expected() -> None:
    assert find_value_drift(_entries(), {"A": "1", "B": "shadow"}) == []


def test_overdue_only_for_pending_states_past_decide_by() -> None:
    assert find_overdue(_entries(), today=date(2026, 12, 5)) == ["B", "C"]
    assert find_overdue(_entries(), today=date(2026, 11, 27)) == ["C"]


def test_format_line_without_findings() -> None:
    assert format_line([], []) == "旗: 乖離なし"


def test_line_lists_every_value_drift() -> None:
    """FL-05: ずれの旗は 5 件で切らず全件表示する。"""
    names = [f"F{i}" for i in range(7)]
    line = format_line(names, ["Z"])
    assert line.startswith("⚠️")
    for n in names:
        assert n in line
    assert "…他" not in line
    assert "判定期日超過 1 件 (Z)" in line


def test_empty_env_falls_back_to_compose_default() -> None:
    entries = (
        FlagEntry("UA", "final", None, "", compose_default=""),
        FlagEntry("OPT", "final", None, "1", compose_default="1"),
    )
    assert find_value_drift(entries, {"UA": "", "OPT": ""}) == []
    assert find_value_drift(entries, {"UA": "", "OPT": "0"}) == ["OPT"]


def test_build_line_reads_registry_file(tmp_path: Path) -> None:
    path = tmp_path / "flags.yaml"
    path.write_text(_YAML, encoding="utf-8")
    assert len(load_registry(path)) == 3
    line = build_flag_drift_line(
        now=datetime(2026, 12, 5, tzinfo=UTC), environ={"A": "1", "B": "x"}, path=path
    )
    assert line is not None
    assert "ずれ 1 件 (B)" in line and "期日超過 2 件 (B, C)" in line


def test_build_line_returns_none_when_registry_is_broken(tmp_path: Path) -> None:
    assert build_flag_drift_line(path=tmp_path / "missing.yaml") is None


def test_findings_per_flag(tmp_path: Path) -> None:
    """JB-15: 旗ごとの drift / overdue を Finding で返し、超過日数を持つ。"""
    from src.ops.flag_drift import check_flag_findings
    from src.storage.run_history import RunHistoryRepository

    reg = tmp_path / "flags.yaml"
    reg.write_text(_YAML, encoding="utf-8")
    repo = RunHistoryRepository(db_path=tmp_path / "flag_findings.db")

    now = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    findings = check_flag_findings(repo, now, environ={"A": "0", "B": "shadow"}, path=reg)
    by_key = {f.key: f for f in findings}
    assert "flags.drift:A" in by_key
    assert by_key["flags.drift:A"].detail == {"expected": "1", "actual": "0"}
    assert "flags.overdue:B" in by_key
    assert by_key["flags.overdue:B"].detail == {"decide_by": "2026-12-04", "days": 6}
    assert "flags.overdue:C" in by_key
    assert by_key["flags.overdue:C"].detail == {"decide_by": "2026-11-01", "days": 39}
