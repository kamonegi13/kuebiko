"""事象ニュース unknowns 関門 (IN-02 / V01 gate, EVENTNEWS_UNKNOWNS_STATED) の単体テスト。"""

from __future__ import annotations

import pytest

from src.eventnews.v8_gate import PromptMembers, apply_v9_slim_gate
from src.eventnews.v8_rows import EventNewsDraftV9Slim


def _sample_draft(unknowns: list[str]) -> EventNewsDraftV9Slim:
    return EventNewsDraftV9Slim(
        headline="Acme breach disclosed",
        bluf="Acme confirmed unauthorized access to customer records.",
        key_points=["Unauthorized access confirmed."],
        facts=[],
        caveats=[],
        unknowns=unknowns,
    )


def _members(text: str, outlet: str = "BleepingComputer") -> PromptMembers:
    return PromptMembers(
        texts={1: text},
        outlets={1: outlet},
        report_ts={1: "2026-12-20T00:00:00Z"},
    )


def test_unknowns_gate_on_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EVENTNEWS_UNKNOWNS_STATED", raising=False)
    draft = _sample_draft(["日本の組織・利用者への影響の有無", "侵入経路の詳細"])
    members = _members("Acme confirmed unauthorized access to customer records in the US.")

    res = apply_v9_slim_gate(draft, members, subject_gate=None, drop=True)
    assert res.draft.unknowns == ["侵入経路の詳細"]
    assert res.dropped == 1


def test_unknowns_gate_off_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_UNKNOWNS_STATED", "0")
    draft = _sample_draft(["日本の組織・利用者への影響の有無", "侵入経路の詳細"])
    members = _members("Acme confirmed unauthorized access to customer records in the US.")

    res = apply_v9_slim_gate(draft, members, subject_gate=None, drop=True)
    assert res.draft.unknowns == ["日本の組織・利用者への影響の有無", "侵入経路の詳細"]
    assert res.dropped == 0


def test_unknowns_gate_drops_ungrounded_japan_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_UNKNOWNS_STATED", "gate")
    draft = _sample_draft(
        [
            "日本の組織・利用者への影響の有無",
            "侵入経路の詳細",
            "トルコ国内の部隊への配備状況",
            "JPCERT からの注意喚起の有無",
        ]
    )
    members = _members("Acme confirmed unauthorized access to customer records in the US.")

    res = apply_v9_slim_gate(draft, members, subject_gate=None, drop=True)
    assert res.draft.unknowns == ["侵入経路の詳細", "トルコ国内の部隊への配備状況"]
    assert res.dropped == 2


def test_unknowns_gate_keeps_japan_lines_when_input_mentions_japan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVENTNEWS_UNKNOWNS_STATED", "gate")
    draft = _sample_draft(["日本の組織・利用者への影響の有無", "侵入経路の詳細"])
    members = _members("Acme confirmed unauthorized access affecting customers in Japan.")

    res = apply_v9_slim_gate(draft, members, subject_gate=None, drop=True)
    assert res.draft.unknowns == ["日本の組織・利用者への影響の有無", "侵入経路の詳細"]
    assert res.dropped == 0
