"""detect ML の候補ごとの確率の記録 (P0-17)。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.assessment import stateful
from src.assessment.detect_score_record import (
    CandidateScoreRecord,
    build_score_records,
    score_record_enabled,
)
from src.assessment.situation_store import SituationStore
from src.storage.run_history import RunHistoryRepository


def _records() -> list[CandidateScoreRecord]:
    return build_score_records(
        run_at="2026-11-05T06:30:00+00:00",
        scores={"b": 0.2, "a": 0.9, "c": 0.5},
        kinds={"a": "breach"},
        llm_input_ids={"a", "c"},
        floor_ids={"c"},
        rollup_ids={"b"},
        threshold=0.856,
        axes_model="m",
    )


def test_build_score_records_marks_prefilter_status_for_every_candidate() -> None:
    recs = _records()

    assert [r.article_id for r in recs] == ["a", "b", "c"]
    by_id = {r.article_id: r for r in recs}
    assert by_id["a"].in_llm_input and not by_id["a"].is_floor
    assert by_id["b"].is_rollup and not by_id["b"].in_llm_input
    assert by_id["c"].is_floor
    assert by_id["b"].kind == "other" and by_id["a"].kind == "breach"


def test_flag_defaults_off_and_turns_on_with_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DETECT_SCORE_RECORD", raising=False)
    assert score_record_enabled() is False
    monkeypatch.setenv("DETECT_SCORE_RECORD", "1")
    assert score_record_enabled() is True


def _store(tmp_path: Path) -> SituationStore:
    db = tmp_path / "t.db"
    RunHistoryRepository(db_path=db)
    return SituationStore(db_path=db)


def _count(store: SituationStore) -> int:
    with store._repo._connect() as conn:  # noqa: SLF001
        return int(conn.execute("SELECT COUNT(*) FROM detect_candidate_records").fetchone()[0])


def test_store_roundtrip_ignores_duplicates_and_purges(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.record_detect_candidates(_records())
    store.record_detect_candidates(_records())

    assert _count(store) == 3
    assert store.purge_detect_candidates(before_iso="2026-11-06") == 3
    assert _count(store) == 0


def _call(store: SituationStore) -> None:
    args: dict[str, Any] = {
        "store": store,
        "run_at": "2026-11-05T06:30:00+00:00",
        "scores": {"a": 0.9, "b": 0.1},
        "kinds": {"a": "breach"},
        "detect_input": [
            {"article_id": "a", "title": "x"},
            {"article_id": "b", "title": "Weekly Vulnerability Roundup"},
        ],
        "llm_input": [{"article_id": "a", "title": "x"}],
        "floor_ids": set(),
    }
    stateful._record_detect_scores(**args)  # noqa: SLF001


def test_record_detect_scores_writes_nothing_when_flag_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DETECT_SCORE_RECORD", raising=False)
    store = _store(tmp_path)

    _call(store)

    assert _count(store) == 0


def test_record_detect_scores_never_raises_when_store_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DETECT_SCORE_RECORD", "1")
    store = _store(tmp_path)

    def boom(_records: object) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(store, "record_detect_candidates", boom)

    _call(store)  # 例外を出さない
