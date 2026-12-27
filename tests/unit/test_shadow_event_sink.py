"""shadow イベントの永続化プロセッサ (SHADOW_EVENT_SINK) とリポジトリの検証。"""

from __future__ import annotations

import ast
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.ops.shadow_event_sink import (
    MAX_STRING_CHARS,
    NOT_PERSISTED,
    SHADOW_EVENT_ALLOWLIST,
    ShadowEventBuffer,
    ShadowRow,
    build_payload,
    make_shadow_event_processor,
    sink_enabled,
)
from src.storage.run_history import RunHistoryRepository

EVENT = SHADOW_EVENT_ALLOWLIST[0]


def _buffer() -> tuple[ShadowEventBuffer, list[ShadowRow]]:
    written: list[ShadowRow] = []

    def writer(batch: Sequence[ShadowRow]) -> None:
        written.extend(batch)

    return ShadowEventBuffer(writer, flush_size=1000, flush_interval=1e9), written


def test_passes_event_through_unchanged_and_enqueues_allowlisted() -> None:
    buf, written = _buffer()
    proc = make_shadow_event_processor(buf, enabled=lambda: True)
    event = {"event": EVENT, "timestamp": "2026-11-27T00:00:00+00:00", "n": 3}
    snapshot = dict(event)

    out = proc(None, "info", event)
    buf.flush()

    assert out is event and out == snapshot
    assert len(written) == 1
    assert written[0][0] == EVENT
    assert json.loads(written[0][2]) == {"n": 3}


def test_ignores_events_not_in_allowlist() -> None:
    buf, written = _buffer()
    proc = make_shadow_event_processor(buf, enabled=lambda: True)

    proc(None, "info", {"event": "some_other_event", "n": 1})
    buf.flush()

    assert written == []


def test_disabled_flag_enqueues_nothing() -> None:
    buf, written = _buffer()
    proc = make_shadow_event_processor(buf, enabled=lambda: False)

    proc(None, "info", {"event": EVENT})
    buf.flush()

    assert written == []


def test_payload_drops_sensitive_keys_and_standard_keys() -> None:
    payload = build_payload(
        {
            "event": EVENT,
            "logger": "x",
            "level": "info",
            "timestamp": "t",
            "api_key": "k",
            "article_title": "t",
            "body_len": 5,
            "Prompt": "p",
            "webhook_url": "u",
            "ok": 1,
            "nested": {"token": "t", "keep": "v"},
        }
    )

    assert payload == {"ok": 1, "nested": {"keep": "v"}}


def test_payload_truncates_long_strings() -> None:
    payload = build_payload({"reason": "x" * 1000})

    assert len(payload["reason"]) == MAX_STRING_CHARS + 1


def test_processor_never_raises_when_buffer_fails() -> None:
    class Broken(ShadowEventBuffer):
        def add(self, row: ShadowRow) -> None:
            raise RuntimeError("boom")

    proc = make_shadow_event_processor(Broken(), enabled=lambda: True)
    event = {"event": EVENT, "x": object()}

    assert proc(None, "info", event) is event


def test_buffer_flush_survives_writer_failure() -> None:
    def writer(batch: Sequence[ShadowRow]) -> None:
        raise OSError("db down")

    buf = ShadowEventBuffer(writer, flush_size=1000, flush_interval=1e9)
    buf.add(("e", "t", "{}"))

    buf.flush()  # 例外を上げない


def test_sink_enabled_respects_flag_and_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHADOW_EVENT_SINK", "1")
    monkeypatch.delenv("READ_ONLY", raising=False)
    assert sink_enabled() is True
    monkeypatch.setenv("READ_ONLY", "1")
    assert sink_enabled() is False
    monkeypatch.delenv("READ_ONLY")
    monkeypatch.setenv("SHADOW_EVENT_SINK", "0")
    assert sink_enabled() is False


def test_repo_roundtrip_count_and_purge(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "s.db")
    now = datetime.now(UTC)
    old = now - timedelta(days=200)
    repo.record_shadow_events(
        [
            ("a", now.isoformat(), "{}"),
            ("a", now.isoformat(), "{}"),
            ("b", now.isoformat(), "{}"),
            ("a", old.isoformat(), "{}"),
        ]
    )

    assert repo.count_shadow_events("a", now - timedelta(days=1)) == 2
    assert repo.count_shadow_events("a", old - timedelta(days=1)) == 3
    from src.storage.data_registry import load_data_registry
    from src.storage.registry_purge import purge_by_registry

    tables, _ = load_data_registry()
    purged = purge_by_registry(
        {"shadow_events": tables["shadow_events"]}, now=now, db_path=repo.db_path
    )
    assert purged["shadow_events"] == 1
    assert repo.count_shadow_events("a", old - timedelta(days=1)) == 2
    assert repo.record_shadow_events([]) == 0


def test_allowlist_covers_in_process_sleep_aware_shadow_events() -> None:
    """11-28 棚卸し: in-process の shadow (sleep 対応の timeout・job 復旧) を永続化する。"""
    for event in (
        "pipeline_clock_jump",
        "pipeline_timeout_with_clock_jump",
        "job_recovery_timeout_retry_shadow",
    ):
        assert event in SHADOW_EVENT_ALLOWLIST


def test_allowlist_drops_removed_shadow_events() -> None:
    """11-28 / FL-10 撤去した旗のイベントは許可リストに残さない。"""
    for event in (
        "grok_summary_ungrounded",
        "ledger_claim_length_gate",
        "geo_rescue_reuse_shadow",
        "synthesis_length_gate_shadow",
        "triage_reuse_shadow",
        "pair_judge_v2_shadow",
    ):
        assert event not in SHADOW_EVENT_ALLOWLIST


def _collect_emitted_log_events() -> tuple[set[str], set[str]]:
    """src/ 全体の AST からログイベント名と _shadow 系 info イベント名を集める (FL-10)。"""
    src_root = Path(__file__).resolve().parents[2] / "src"
    all_emitted: set[str] = set()
    shadow_info: set[str] = set()
    for path in sorted(src_root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        consts: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if (
                        isinstance(tgt, ast.Name)
                        and isinstance(node.value, ast.Constant)
                        and isinstance(node.value.value, str)
                    ):
                        consts[tgt.id] = node.value.value
                        if tgt.id == "SHADOW_EVENT" or tgt.id.endswith("_SHADOW_EVENT"):
                            all_emitted.add(node.value.value)
                            shadow_info.add(node.value.value)
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                consts[node.target.id] = node.value.value
                if node.target.id == "SHADOW_EVENT" or node.target.id.endswith("_SHADOW_EVENT"):
                    all_emitted.add(node.value.value)
                    shadow_info.add(node.value.value)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("info", "warning", "error", "debug")
                and node.args
            ):
                arg = node.args[0]
                val: str | None = None
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    val = arg.value
                elif isinstance(arg, ast.Name) and arg.id in consts:
                    val = consts[arg.id]
                if val is not None:
                    all_emitted.add(val)
                    if node.func.attr == "info" and "_shadow" in val:
                        shadow_info.add(val)
    return all_emitted, shadow_info


def test_every_shadow_event_is_persisted_or_explicitly_not() -> None:
    """FL-10: _shadow を emit する名前は allowlist か NOT_PERSISTED のどちらかに必ず載る。"""
    _, shadow_info = _collect_emitted_log_events()
    allow = set(SHADOW_EVENT_ALLOWLIST)
    not_persisted = set(NOT_PERSISTED)

    assert not (allow & not_persisted), (
        f"allowlist と NOT_PERSISTED が重複: {allow & not_persisted}"
    )
    unclassified = sorted(shadow_info - allow - not_persisted)
    assert not unclassified, (
        "shadow イベントが SHADOW_EVENT_ALLOWLIST にも NOT_PERSISTED にもありません: "
        f"{unclassified}"
    )
    stale_not_persisted = sorted(not_persisted - shadow_info)
    assert not stale_not_persisted, (
        f"emit されなくなった名前が NOT_PERSISTED に残っています: {stale_not_persisted}"
    )
    empty_reasons = [k for k, v in NOT_PERSISTED.items() if not v.strip()]
    assert not empty_reasons, f"NOT_PERSISTED に理由が空の項目があります: {empty_reasons}"


def test_allowlist_names_are_emitted() -> None:
    """FL-10: SHADOW_EVENT_ALLOWLIST の全名前が src/ から実際に emit されている。"""
    all_emitted, _ = _collect_emitted_log_events()
    stale = sorted(set(SHADOW_EVENT_ALLOWLIST) - all_emitted)
    assert not stale, f"src/ で emit されない名前が SHADOW_EVENT_ALLOWLIST に残っています: {stale}"
