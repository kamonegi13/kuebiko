"""JobOutcome 型・adapter・集約・永続化のテスト (M2 移行 1)。"""

from __future__ import annotations

import json
from pathlib import Path

from src.scheduler.job_outcome import (
    JobOutcome,
    aggregate,
    legacy_status,
    outcome_from_result,
)
from src.storage.run_history import RunHistoryRepository


def test_error_dict_is_failed() -> None:
    out = outcome_from_result({"error": "upstream timeout"})
    assert out.status == "failed"
    assert out.reason == "upstream timeout"

    probe = outcome_from_result({"probe_broken": True})
    assert probe.status == "failed"
    assert probe.reason == "probe_broken"


def test_outcome_from_result_variants() -> None:
    existing = JobOutcome("degraded", counts={"a": 1}, reason="partial")
    assert outcome_from_result(existing) is existing

    none_out = outcome_from_result(None)
    assert none_out == JobOutcome("ok", reason="untyped")

    skipped = outcome_from_result({"skipped": "flag_off"})
    assert skipped == JobOutcome("skipped", reason="flag_off")

    counts_out = outcome_from_result({"fetched": 10, "ok": True, "label": "x", "saved": 3})
    assert counts_out == JobOutcome("ok", counts={"fetched": 10, "saved": 3})


def test_aggregate_one_failed_step_is_degraded() -> None:
    agg = aggregate(
        [
            ("step_a", JobOutcome("ok")),
            ("step_b", JobOutcome("failed", reason="boom")),
            ("step_c", JobOutcome("skipped", reason="heavy_window")),
        ]
    )
    assert agg.status == "degraded"
    assert agg.counts == {"ok": 1, "empty": 0, "skipped": 1, "degraded": 0, "failed": 1}
    assert "failed: step_b" in agg.reason
    assert "skipped: step_c" in agg.reason


def test_aggregate_all_branches() -> None:
    assert aggregate([]).status == "empty"
    assert aggregate([("a", JobOutcome("failed")), ("b", JobOutcome("failed"))]).status == "failed"
    assert (
        aggregate([("a", JobOutcome("skipped")), ("b", JobOutcome("skipped"))]).status == "skipped"
    )
    assert aggregate([("a", JobOutcome("empty")), ("b", JobOutcome("skipped"))]).status == "empty"
    assert aggregate([("a", JobOutcome("ok")), ("b", JobOutcome("empty"))]).status == "ok"


def test_legacy_status_mapping() -> None:
    assert legacy_status(JobOutcome("ok")) == "succeeded"
    assert legacy_status(JobOutcome("empty")) == "succeeded"
    assert legacy_status(JobOutcome("skipped")) == "succeeded"
    assert legacy_status(JobOutcome("degraded")) == "partial_failure"
    assert legacy_status(JobOutcome("failed")) == "failed"


def test_record_job_run_persists_outcome_columns(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "outcome.db")
    out = JobOutcome(
        status="degraded",
        counts={"fetched": 5, "failed": 1},
        reason="contact ops@example.com failed",
    )
    repo.record_job_run("demo-job", status=legacy_status(out), detail="d", outcome=out)

    with repo._connect() as conn:
        last = conn.execute(
            "SELECT status, outcome, reason, counts_json FROM job_last_run WHERE job_id = ?",
            ("demo-job",),
        ).fetchone()
        log = conn.execute(
            "SELECT status, outcome, reason, counts_json FROM job_run_log WHERE job_id = ?",
            ("demo-job",),
        ).fetchone()
    assert last is not None and log is not None
    for row in (last, log):
        assert row["status"] == "partial_failure"
        assert row["outcome"] == "degraded"
        assert "ops@example.com" not in row["reason"]
        assert "<masked-email>" in row["reason"]
        assert json.loads(row["counts_json"]) == {"failed": 1, "fetched": 5}
