"""M13 内容の関門の記録とモード解決テスト。"""

from __future__ import annotations

from typing import Any

import pytest

from src.content_gates import record
from src.content_gates.record import EVENT, FAILED_EVENT, record_hits
from src.content_gates.spec import CheckHit, CheckSpec, check_mode
from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST, build_payload


def _dummy_spec(mode_env: str | None = "TEST_CONTENT_GATE_MODE") -> CheckSpec:
    return CheckSpec(
        name="dummy_check",
        product="article_summary",
        fields=("summary",),
        failure="format",
        compares="summary と形式規則",
        action="drop",
        mode_env=mode_env,
        where="src.content_gates.record:record_hits",
        checker="src.content_gates.record:record_hits",
    )


def test_event_is_allowlisted() -> None:
    """content_gate_hit と content_gate_failed が shadow_event_sink の許可リストにある。"""
    assert EVENT in SHADOW_EVENT_ALLOWLIST
    assert FAILED_EVENT in SHADOW_EVENT_ALLOWLIST


def test_payload_has_no_sentence(monkeypatch: pytest.MonkeyPatch) -> None:
    """before に架空の文を渡し、記録 payload の全値にその文が含まれない。"""
    captured: list[dict[str, Any]] = []

    def _fake_info(event: str, **kwargs: Any) -> None:
        captured.append({"event": event, **kwargs})

    monkeypatch.setattr(record._log, "info", _fake_info)
    secret_sentence = "これは秘密の本文センテンスXYZ98765です"
    hit = CheckHit(
        field_name="summary",
        rule="omission_remark",
        before=secret_sentence,
        after="",
        detail="len=21",
    )
    record_hits(_dummy_spec(mode_env=None), "art-1", [hit], applied=True)
    assert len(captured) == 1
    payload = build_payload(captured[0])
    # 必須欄が shadow_event_sink に落とされずにすべて残る
    for required in (
        "check",
        "product",
        "item_ref",
        "field_name",
        "rule",
        "detail",
        "detail_hash",
        "action",
        "mode",
        "applied",
    ):
        assert required in payload, f"必須欄 {required} が payload から欠落しています"
    for val in payload.values():
        assert secret_sentence not in str(val)
    assert len(str(payload["detail_hash"])) == 12


def test_unknown_mode_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """未知のモード文字列は安全側 '0' に倒す。mode_env=None は常に '1'。"""
    spec = _dummy_spec("SUMMARY_IDENTIFIER_CHECK")
    monkeypatch.setenv("SUMMARY_IDENTIFIER_CHECK", "bogus")
    assert check_mode(spec) == "0"

    monkeypatch.setenv("SUMMARY_IDENTIFIER_CHECK", "shadow")
    assert check_mode(spec) == "shadow"

    monkeypatch.setenv("SUMMARY_IDENTIFIER_CHECK", "1")
    assert check_mode(spec) == "1"

    monkeypatch.delenv("SUMMARY_IDENTIFIER_CHECK", raising=False)
    assert check_mode(spec) == "shadow"

    assert check_mode(_dummy_spec(mode_env=None)) == "1"
