"""要約の識別子の照合 (C6) の純関数と shadow の記録。"""

from __future__ import annotations

from typing import Any

import pytest

from src.pipeline import summary_identifier_check as m
from src.pipeline.body_limits import MAX_STORED_BODY_CHARS

BODY = "A flaw CVE-2026-1111 in version 4.2.1 was exploited from 203.0.113.7 today."


def test_grounded_identifiers_count_zero() -> None:
    r = m.count_ungrounded_identifiers({"summary": "CVE-2026-1111 を悪用 (203.0.113.7)"}, BODY)
    assert r.total == 0


def test_ungrounded_cve_and_ip_counted_by_kind() -> None:
    r = m.count_ungrounded_identifiers(
        {"summary": "CVE-2026-9999 と 198.51.100.9 が関与", "bluf": "CVE-2026-1111"}, BODY
    )
    assert dict(r.by_kind) == {"cve": 1, "ip": 1}


def test_ungrounded_version_counted() -> None:
    r = m.count_ungrounded_identifiers({"summary": "version 9.9.9 で修正"}, BODY)
    assert dict(r.by_kind) == {"version": 1}


def test_none_fields_are_ignored() -> None:
    assert m.count_ungrounded_identifiers({"analyst_note": None}, BODY).total == 0


def test_body_checkable_rules() -> None:
    assert not m.is_body_checkable("   ")
    assert not m.is_body_checkable("x" * MAX_STORED_BODY_CHARS)
    assert m.is_body_checkable(BODY)


def _capture(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(m._log, "info", lambda e, **kw: calls.append((e, kw)))
    return calls


def test_flag_off_logs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(m.SUMMARY_IDENTIFIER_CHECK_ENV, raising=False)
    calls = _capture(monkeypatch)
    m.record_summary_identifier_shadow(
        article_id="a1", fields={"summary": "CVE-2026-9999"}, body=BODY
    )
    assert calls == []


def test_shadow_logs_counts_without_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(m.SUMMARY_IDENTIFIER_CHECK_ENV, "shadow")
    calls = _capture(monkeypatch)
    m.record_summary_identifier_shadow(
        article_id="a1", fields={"summary": "CVE-2026-9999"}, body=BODY
    )
    assert len(calls) == 1
    event, kw = calls[0]
    assert event == "summary_identifier_ungrounded"
    assert kw == {"article_id": "a1", "total": 1, "n_cve": 1}


def test_shadow_skips_when_body_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(m.SUMMARY_IDENTIFIER_CHECK_ENV, "shadow")
    calls = _capture(monkeypatch)
    m.record_summary_identifier_shadow(
        article_id="a1", fields={"summary": "CVE-2026-9999"}, body=""
    )
    assert calls == []


def test_title_and_link_text_count_as_material(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(m.SUMMARY_IDENTIFIER_CHECK_ENV, "shadow")
    calls = _capture(monkeypatch)
    m.record_summary_identifier_shadow(
        article_id="a1",
        fields={"summary": "CVE-2026-7777 と CVE-2026-8888"},
        body=BODY,
        title="CVE-2026-7777",
        extra_material="see CVE-2026-8888",
    )
    assert calls == []


def test_event_is_in_shadow_allowlist() -> None:
    from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST

    assert m.EVENT_NAME in SHADOW_EVENT_ALLOWLIST


def test_version_v2_env_name_matches_eventnews() -> None:
    from src.eventnews.identifier_gate import VERSION_V2_ENV

    assert m.VERSION_V2_ENV == VERSION_V2_ENV
