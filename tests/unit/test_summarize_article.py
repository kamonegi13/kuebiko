"""Tests for summary output shape logging (LM-01 / M8 step 6)."""

from __future__ import annotations

import json

import pytest

from src.pipeline import briefing
from src.pipeline.summary import MitreEvidence, SummaryEvidenceOutput


def test_output_shape_log_has_no_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """LM-01: summary_output_shape logs only numbers/enums and never emits article text."""
    captured: list[tuple[str, dict[str, object]]] = []

    class _CapLog:
        def info(self, event: str, **kwargs: object) -> None:
            captured.append((event, kwargs))

    monkeypatch.setattr(briefing, "_log", _CapLog())

    secret_tokens = [
        "SECRET_TITLE_TOKEN",
        "SECRET_SUMMARY_BODY",
        "SECRET_BLUF_SENTENCE",
        "SECRET_NOTE_TEXT",
        "SECRET_REMEDY_TEXT",
        "SECRET_QUOTE_EXCERPT",
        "secret-victim-corp.invalid",
        "SecretMalwareX",
    ]
    summary = SummaryEvidenceOutput(
        title_ja="SECRET_TITLE_TOKEN",
        bluf="SECRET_BLUF_SENTENCE",
        importance="high",
        category="breach",
        summary="SECRET_SUMMARY_BODY",
        analyst_note="SECRET_NOTE_TEXT",
        remediation="SECRET_REMEDY_TEXT",
        iocs=["secret-victim-corp.invalid"],
        mitre_techniques=["T1190"],
        mitre_evidence=[MitreEvidence(technique="T1190", quote="SECRET_QUOTE_EXCERPT")],
        malware_families=["SecretMalwareX"],
        tools=["PsExec"],
        victim_orgs=["SecretCorp"],
        victim_country="JP",
        involved_countries=["JP", "US"],
        pmesii_axes=["I-cyber"],
        routing_flags={"dedup_key": "secret-key"},
        diamond={"technical": "SECRET_TECH"},
    )

    payload = briefing.log_summary_output_shape(
        summary,
        article_id="rss:test-1",
        model="kuebiko-sft:s27det28c",
        denied=False,
        attempts=1,
        cap_hit=False,
        max_tokens=4096,
        raw_chars=500,
        ws_chars=50,
    )

    assert len(captured) == 1
    event_name, logged = captured[0]
    assert event_name == "summary_output_shape"
    assert logged == payload
    assert "len_technical_total" not in logged

    expected_keys = {
        "article_id",
        "model",
        "denied",
        "attempts",
        "cap_hit",
        "max_tokens",
        "raw_chars",
        "ws_ratio",
        "len_title_ja",
        "len_bluf",
        "len_summary",
        "len_analyst_note",
        "len_remediation",
        "n_iocs",
        "n_mitre",
        "n_malware",
        "n_tools",
        "n_victim_orgs",
        "n_countries",
        "n_pmesii",
        "n_mitre_evidence",
        "len_mitre_evidence",
        "len_routing_flags",
        "len_diamond",
    }
    assert set(logged.keys()) == expected_keys
    assert logged["raw_chars"] == 500
    assert logged["ws_ratio"] == 0.1
    assert logged["n_mitre_evidence"] == 1
    len_me = logged["len_mitre_evidence"]
    assert isinstance(len_me, int) and len_me > 0

    serialized = json.dumps(logged, ensure_ascii=False)
    for secret in secret_tokens:
        assert secret not in serialized
