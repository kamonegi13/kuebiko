"""src/cti/japan_evidence.py の単体テスト (KB-0-06 / G-11)。"""

from __future__ import annotations

import pytest

from src.cti.japan_evidence import (
    claim_has_japan_subject,
    has_japan_link_evidence,
    has_japan_mention,
    kb_japan_evidence_mode,
)


class _StubKB:
    def __init__(self, jp_names: set[str]) -> None:
        self._jp = jp_names

    def is_japan_entity(self, raw_name: str) -> bool:
        return raw_name in self._jp


def test_default_flag_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KB_JAPAN_EVIDENCE", raising=False)
    assert kb_japan_evidence_mode() == "0"


def test_has_japan_mention() -> None:
    assert has_japan_mention("日本国内での影響") is True
    assert has_japan_mention("JPCERT/CC advisory") is True
    assert has_japan_mention("トルコ国内の障害") is False
    assert has_japan_mention("") is False


def test_flag_off_matches_legacy_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    """H1: KB_JAPAN_EVIDENCE=0 では従来の _CJK_RE ヒューリスティックを完全再現する。"""
    monkeypatch.setenv("KB_JAPAN_EVIDENCE", "0")
    # 台湾・中国の漢字組織でも旧動作は True (KB=0 で挙動不変)
    assert (
        has_japan_link_evidence(
            claim="侵害事案",
            anchors=["victim_org:中華電信"],
            entity_keys=[],
            evidence_text="telecom breach",
            jp_keys=frozenset({"country:jp"}),
            evidence_prefix_chars=200,
            kb=_StubKB(set()),
        )
        is True
    )
    # ローマ字の日本企業は旧動作では False
    assert (
        has_japan_link_evidence(
            claim="breach",
            anchors=["victim_org:TEPCO"],
            entity_keys=[],
            evidence_text="utility breach",
            jp_keys=frozenset({"country:jp"}),
            evidence_prefix_chars=200,
            kb=_StubKB({"TEPCO"}),
        )
        is False
    )


def test_flag_on_uses_kb_instead_of_cjk_heuristic(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stage 1 (KB_JAPAN_EVIDENCE=1): 漢字偽陽性を抑止し、ローマ字日本企業を拾う。"""
    monkeypatch.setenv("KB_JAPAN_EVIDENCE", "1")
    kb = _StubKB({"TEPCO", "東京電力"})
    assert (
        has_japan_link_evidence(
            claim="侵害事案",
            anchors=["victim_org:中華電信"],
            entity_keys=[],
            evidence_text="telecom breach",
            jp_keys=frozenset({"country:jp"}),
            evidence_prefix_chars=200,
            kb=kb,
        )
        is False
    )
    assert (
        has_japan_link_evidence(
            claim="breach",
            anchors=["victim_org:TEPCO"],
            entity_keys=[],
            evidence_text="utility breach",
            jp_keys=frozenset({"country:jp"}),
            evidence_prefix_chars=200,
            kb=kb,
        )
        is True
    )
    assert claim_has_japan_subject("TEPCO", kb=kb) is True
