"""SummaryOutput / SummaryEvidenceOutput の JSON Schema 上限テスト (LM-01)。"""

from __future__ import annotations

from src.pipeline.summary import _LIST_MAX_ITEMS, SummaryEvidenceOutput, SummaryOutput

_EXPECTED_MAX_ITEMS: dict[str, int] = {
    "iocs": 200,
    "mitre_techniques": 30,
    "mitre_evidence": 12,
    "malware_families": 30,
    "tools": 30,
    "victim_orgs": 60,
    "involved_countries": 25,
    "pmesii_axes": 8,
}


def test_list_fields_have_max_items() -> None:
    """全 list 欄に LM-01 表どおりの maxItems が付くこと (mitre_evidence は 12)。"""
    assert _LIST_MAX_ITEMS == _EXPECTED_MAX_ITEMS

    base_props = SummaryOutput.model_json_schema()["properties"]
    for field, limit in _EXPECTED_MAX_ITEMS.items():
        if field == "mitre_evidence":
            assert field not in base_props
            continue
        assert base_props[field]["maxItems"] == limit

    ev_schema = SummaryEvidenceOutput.model_json_schema()
    ev_props = ev_schema["properties"]
    for field, limit in _EXPECTED_MAX_ITEMS.items():
        assert ev_props[field]["maxItems"] == limit
    assert "mitre_evidence" in ev_schema["required"]


def test_no_string_max_length_in_summary_schema() -> None:
    """文字列欄に maxLength を入れない (09-26 暴走誘発の再発防止、LM-01)。"""
    props = SummaryEvidenceOutput.model_json_schema()["properties"]
    for name, spec in props.items():
        assert "maxLength" not in spec, f"string maxLength forbidden on {name}"
