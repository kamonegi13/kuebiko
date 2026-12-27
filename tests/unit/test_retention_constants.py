"""replay の材料として延ばした retention の既定値を台帳で固定する (2026-10-29 / M10)。"""

from __future__ import annotations

from src.assessment import ledger
from src.storage import (
    repo_event_edge_records,
    repo_llm_usage,
    repo_routing_v2_shadow,
)
from src.storage.data_registry import load_data_registry
from src.storage.records import DEFAULT_LOG_RETENTION_DAYS
from src.ui.services import maintenance


def test_detection_log_and_semantic_skips_keep_365_days() -> None:
    tables, _ = load_data_registry()
    assert ledger._DETECTION_LOG_RETENTION_DAYS == 365  # noqa: SLF001
    assert not hasattr(maintenance, "_DETECTION_LOG_RETENTION_DAYS")
    assert tables["dedup_semantic_skips"].retention.days == 365


def test_run_logs_and_job_run_log_retention() -> None:
    tables, _ = load_data_registry()
    assert DEFAULT_LOG_RETENTION_DAYS == 30
    assert tables["job_run_log"].retention.days == 180


def test_shadow_tables_keep_180_days() -> None:
    tables, _ = load_data_registry()
    assert repo_routing_v2_shadow.DEFAULT_RETENTION_DAYS == 180
    assert tables["routing_v2_shadow"].retention.days == 180
    assert tables["shadow_events"].retention.days == 180


def test_llm_usage_keeps_365_days() -> None:
    tables, _ = load_data_registry()
    assert repo_llm_usage._RETENTION_DAYS == 365  # noqa: SLF001
    assert tables["llm_usage"].retention.days == 365


def test_previously_unbounded_tables_have_180_day_registry_retention() -> None:
    tables, _ = load_data_registry()
    for name in (
        "generation_inputs",
        "event_pair_shadow",
        "summary_embeddings",
        "event_draft_rejects",
    ):
        assert tables[name].retention.purge == "registry"
        assert tables[name].retention.days == 180


def test_event_edge_records_keep_180_days() -> None:
    tables, _ = load_data_registry()
    assert repo_event_edge_records.DEFAULT_RETENTION_DAYS == 180
    assert tables["event_edge_records"].retention.days == 180
