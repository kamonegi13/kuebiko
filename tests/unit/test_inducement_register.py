"""誘発の台帳 (M14 / config/inducements.yaml) の読み込み・検証テスト。"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.tools.inducement_register import (
    Inducement,
    load_inducements,
    validate_inducements,
)


def test_load_all_in_and_is_entries() -> None:
    """IN-01〜IN-18 と IS-01〜IS-13 の全 31 件が台帳に登録され検証を通る。"""
    items = load_inducements()
    ids = {item.id for item in items}
    expected = {f"IN-{i:02d}" for i in range(1, 19)} | {f"IS-{i:02d}" for i in range(1, 14)}
    assert ids == expected
    assert len(items) == 31


def test_fixed_trained_input_requires_replay_evidence(tmp_path: Path) -> None:
    """touches_trained_input=True かつ status=fixed は replay の evidence_source を必須とする。"""
    flags_yaml = tmp_path / "runtime_flags.yaml"
    flags_yaml.write_text(
        "flags:\n"
        "  TEST_FLAG:\n"
        "    evidence_source: 'manual: none'\n"
        "  GOOD_FLAG:\n"
        "    evidence_source: 'file:data/eval/replay/20261228_v01/report.json'\n",
        encoding="utf-8",
    )

    bad = Inducement(
        id="IN-99",
        cls=("I1",),
        step="event_news",
        location="prompts/eventnews/refine_v9_slim.j2:test",
        touches_trained_input=True,
        flag="TEST_FLAG",
        status="fixed",
        next_teacher=False,
    )
    errs = validate_inducements((bad,), flags_path=flags_yaml)
    assert len(errs) == 1
    assert "file:data/eval/replay/" in errs[0]

    good = bad.model_copy(update={"flag": "GOOD_FLAG"})
    assert validate_inducements((good,), flags_path=flags_yaml) == []


def test_forbid_extra_fields() -> None:
    with pytest.raises(Exception):  # noqa: B017
        Inducement.model_validate(
            {
                "id": "IN-01",
                "cls": ["I1"],
                "step": "event_news",
                "location": "x:y",
                "touches_trained_input": False,
                "status": "open",
                "next_teacher": False,
                "unknown_key": 1,
            }
        )
