"""CT-07 (a) 台帳の拡大証拠検査器のテスト。"""

from __future__ import annotations

from typing import Any

import pytest

from src.assessment.situation_store import RevisionRow
from src.assessment.stateful import _final_delta
from src.content_gates import record
from src.content_gates.ledger_escalation import (
    SPEC_LEDGER_ESCALATION,
    escalation_evidence_hits,
    has_new_support,
)
from src.content_gates.record import record_hits
from src.content_gates.spec import check_mode
from src.synthesis.grounded.estimate import EvidenceItem


def test_shadow_keeps_delta_and_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """shadow モードでは delta=escalated を維持したまま content_gate_hit を記録する。"""
    monkeypatch.setenv("LEDGER_ESCALATION_EVIDENCE", "shadow")
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(record._log, "info", lambda ev, **kw: captured.append({"event": ev, **kw}))

    prev = RevisionRow(
        situation_id="s1",
        rev=1,
        claim="c",
        claim_type="ongoing_activity",
        leading_hypothesis="organized_state_op",
        confidence="moderate",
        confidence_basis="",
        hypotheses_json="[]",
        assumptions_json="[]",
        missing_json="[]",
        indicators_json="[]",
        implication="",
        delta_type="opened",
        delta_note="",
        created_at="2026-12-20T00:00:00+00:00",
    )
    ev = [
        EvidenceItem(
            article_id="new-1",
            polarity="neutral",
            source_tier="tier2",
            attribution_basis="unattributed",
            excerpt="neutral excerpt",
        )
    ]
    mode = check_mode(SPEC_LEDGER_ESCALATION)
    enforced = mode == "1"
    assert mode == "shadow"
    supported = has_new_support(ev, {"new-1"})
    delta_without = _final_delta(
        prev=prev,
        was_dormant=False,
        leading="organized_state_op",
        confidence="moderate",
        claim="c",
        scope_expanded=True,
        has_new_support=True,
    )
    delta = _final_delta(
        prev=prev,
        was_dormant=False,
        leading="organized_state_op",
        confidence="moderate",
        claim="c",
        scope_expanded=True,
        has_new_support=supported or not enforced,
    )
    assert delta == "escalated"
    hits = escalation_evidence_hits(delta_without, ev, {"new-1"}, after_delta=delta)
    record_hits(SPEC_LEDGER_ESCALATION, "s1", hits, applied=enforced)
    assert len(captured) == 1
    assert captured[0]["check"] == "ledger_escalation_evidence"
    assert captured[0]["applied"] is False
