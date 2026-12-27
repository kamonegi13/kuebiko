"""事象ニュースの帰属の関門 (旗 EVENTNEWS_ENTITY_GATE、entity_grounding)。LLM は fake。"""

from __future__ import annotations

import json
from typing import Any

import pytest
import structlog

from src.cti.actor_normalizer import ActorAlias, ActorAliasRegistry
from src.eventnews import anchored_generator, entity_grounding, fact_anchor
from src.eventnews.entity_grounding import (
    ENTITY_FAR_FROM_ANCHOR,
    ENTITY_UNSUPPORTED,
    EntityGate,
    entity_findings,
    line_entities,
    subject_entities,
)
from src.eventnews.fact_anchor import AnchoredEventNewsDraft, AnchoredFactItem
from tests.unit.n20_t5_fixtures import ALLOWED, members


@pytest.fixture(autouse=True)
def _legacy_flag_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", "0")


SRC_1 = (
    "Acme Corp disclosed a breach on Monday. "
    + "Filler sentence about unrelated background matters. " * 12
    + "Mandiant analyst John Doe said the intrusion used stolen credentials."
)
SRC_2 = "Globex Inc reported a separate outage. Volt Typhoon was not mentioned by Acme Corp."
TEXTS = {1: SRC_1, 2: SRC_2}
ANCHOR_QUOTE = "the intrusion used stolen credentials"
ANCHOR_BREACH = "Acme Corp disclosed a breach on Monday"


def _registry() -> ActorAliasRegistry:
    return ActorAliasRegistry(
        actors=(
            ActorAlias(
                id="volt_typhoon", canonical="Volt Typhoon", aliases=("ボルト・タイフーン",)
            ),
        )
    )


GATE = EntityGate(actors=_registry(), attribution="BleepingComputer")


def _kinds(text: str, anchor: str, idx: int = 1, section: str = "facts") -> list[str]:
    return [f.kind for f in entity_findings(text, anchor, idx, TEXTS, GATE, section=section)]


class TestLineEntities:
    def test_extracts_terms_identifiers_and_actors_once(self) -> None:
        ents = line_entities("Volt Typhoon が CVE-2026-1234 を Acme で悪用した", _registry())
        assert [(e.kind, e.surface) for e in ents] == [
            ("actor", "Volt Typhoon"),
            ("ident", "CVE-2026-1234"),
            ("term", "Acme"),
        ]

    def test_actor_alias_in_japanese_is_one_actor(self) -> None:
        ents = line_entities("ボルト・タイフーンが侵入した", _registry())
        assert [e.kind for e in ents] == ["actor"]

    def test_generic_words_are_not_entities(self) -> None:
        assert line_entities("サーバーのパスワードが漏洩した", None) == []

    def test_subject_is_names_before_marker(self) -> None:
        text = "Mandiant の John Doe は Acme の侵入について述べた"
        ents = line_entities(text, None)
        assert [e.surface for e in subject_entities(text, ents)] == ["Mandiant", "John Doe"]

    def test_subject_without_marker_is_first_name(self) -> None:
        text = "Acme と Globex に影響"
        assert [e.surface for e in subject_entities(text, line_entities(text, None))] == ["Acme"]


class TestUnsupported:
    def test_name_in_own_source_passes(self) -> None:
        assert _kinds("Acme Corp が侵害を公表した。", ANCHOR_BREACH) == []

    def test_name_only_in_other_source_is_source_shift(self) -> None:
        found = entity_findings("Globex が侵害を公表した。", ANCHOR_BREACH, 1, TEXTS, GATE)
        assert [(f.kind, f.detail) for f in found] == [(ENTITY_UNSUPPORTED, "other_source")]

    def test_latin_name_nowhere_is_flagged(self) -> None:
        found = entity_findings("Initech が侵害を公表した。", ANCHOR_BREACH, 1, TEXTS, GATE)
        assert [(f.kind, f.detail) for f in found] == [(ENTITY_UNSUPPORTED, "nowhere")]

    def test_katakana_nowhere_is_not_judged(self) -> None:
        assert _kinds("ヘリオトロープ社が侵害を公表した。", ANCHOR_BREACH) == []

    def test_outlet_name_is_attribution_not_violation(self) -> None:
        assert _kinds("BleepingComputer によると Acme Corp が侵害を公表した。", ANCHOR_BREACH) == []

    def test_actor_matched_by_alias(self) -> None:
        texts = {1: "Analysts tied it to ボルト・タイフーン activity in the region."}
        found = entity_findings(
            "Volt Typhoon の活動とされる。",
            "tied it to ボルト・タイフーン activity",
            1,
            texts,
            GATE,
        )
        assert found == []

    def test_actor_in_other_source(self) -> None:
        found = entity_findings("Volt Typhoon が関与した。", ANCHOR_BREACH, 1, TEXTS, GATE)
        assert [(f.kind, f.detail) for f in found] == [(ENTITY_UNSUPPORTED, "other_source")]

    def test_identifier_in_other_source(self) -> None:
        texts = {1: "The vendor fixed the bug.", 2: "Tracked as CVE-2026-0002."}
        found = entity_findings(
            "CVE-2026-0002 を修正した。", "The vendor fixed the bug", 1, texts, GATE
        )
        assert [f.kind for f in found] == [ENTITY_UNSUPPORTED]

    def test_discrepancies_accept_any_source(self) -> None:
        assert (
            _kinds("Globex と Acme の報道が食い違う。", ANCHOR_BREACH, section="discrepancies")
            == []
        )

    def test_absence_claim_accepts_any_source(self) -> None:
        assert _kinds("Globex の関与は確認されていない。", ANCHOR_BREACH, idx=0) == []


class TestProximity:
    def test_subject_near_anchor_passes(self) -> None:
        assert (
            _kinds("Mandiant の John Doe は盗まれた認証情報が使われたと述べた。", ANCHOR_QUOTE)
            == []
        )

    def test_subject_far_from_anchor_is_flagged(self) -> None:
        # アナリストの発言を、記事の冒頭の被害企業の発言に付け替えた
        assert _kinds("Acme Corp は盗まれた認証情報が使われたと述べた。", ANCHOR_QUOTE) == [
            ENTITY_FAR_FROM_ANCHOR
        ]

    def test_window_is_configurable(self) -> None:
        wide = EntityGate(actors=None, window=100_000)
        text = "Acme Corp は盗まれた認証情報が使われたと述べた。"
        assert entity_findings(text, ANCHOR_QUOTE, 1, TEXTS, wide) == []

    def test_no_anchor_skips_proximity(self) -> None:
        assert _kinds("Acme Corp は盗まれた認証情報が使われたと述べた。", "") == []

    def test_discrepancies_skip_proximity(self) -> None:
        text = "Acme Corp は盗まれた認証情報が使われたと述べた。"
        assert _kinds(text, ANCHOR_QUOTE, section="discrepancies") == []

    def test_unlocatable_anchor_is_not_judged(self) -> None:
        assert (
            entity_grounding.far_from_anchor(line_entities("Acme", None)[0], "zzz", SRC_1, 10)
            is None
        )


def _row(text: str, anchor: str, idx: int = 1) -> AnchoredFactItem:
    return AnchoredFactItem(text=text, source_index=idx, paragraph=1, section="what", anchor=anchor)


class TestAnchorGateIntegration:
    def test_without_gate_is_unchanged(self) -> None:
        row = _row("Globex が侵害を公表した。", ANCHOR_BREACH)
        assert fact_anchor.line_issues(row, TEXTS) == []

    def test_with_gate_adds_kinds_and_detail(self) -> None:
        draft = AnchoredEventNewsDraft(
            headline="h",
            bluf="b",
            facts=[
                _row("Acme Corp が侵害を公表した。", ANCHOR_BREACH),
                _row("Globex が侵害を公表した。", ANCHOR_BREACH),
            ],
        )
        result = fact_anchor.apply_anchor_gate(draft, TEXTS, drop=True, entity_gate=GATE)
        assert result.dropped == 1
        assert [i.kind for i in result.issues] == [ENTITY_UNSUPPORTED]
        assert fact_anchor.entity_issue_counts(result.issues) == {
            "entity_unsupported:other_source": 1
        }

    def test_one_issue_per_kind_per_line(self) -> None:
        row = _row("Globex と Initech が侵害を公表した。", ANCHOR_BREACH)
        assert fact_anchor.line_issues(row, TEXTS, entity_gate=GATE) == [ENTITY_UNSUPPORTED]


class _FakeLLM:
    def __init__(self, outputs: list[AnchoredEventNewsDraft]) -> None:
        self.outputs = list(outputs)
        self.calls = 0

    async def generate_structured(self, **_: Any) -> AnchoredEventNewsDraft:
        self.calls += 1
        return self.outputs.pop(0)


#: fixtures の BODY_1 に在る anchor と、BODY_2 にだけ在る名前 (Japan は英字の語)
_ANCHOR_1 = "versions up to 9.1 are affected and released a patch"


def _gen_draft() -> AnchoredEventNewsDraft:
    return AnchoredEventNewsDraft(
        headline="h",
        bluf="b",
        facts=[
            _row("9.1 までの版が影響を受ける。", _ANCHOR_1),
            _row("Japan の製造業が標的になった。", _ANCHOR_1),
        ],
    )


@pytest.mark.parametrize(("mode", "facts"), [("0", 2), ("shadow", 2), ("1", 1)])
async def test_generate_respects_flag(
    mode: str, facts: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EVENTNEWS_ENTITY_GATE", mode)
    llm = _FakeLLM([_gen_draft()])
    with structlog.testing.capture_logs() as logs:
        draft = await anchored_generator.generate_anchored_draft(members(), ALLOWED, llm)  # type: ignore[arg-type]
    assert len(draft.facts) == facts
    assert llm.calls == 1  # 帰属の違反では作り直さない
    shadow = [e for e in logs if e["event"] == "eventnews_entity_gate_shadow"]
    if mode == "shadow":
        assert shadow[0]["entity"] == {"entity_unsupported:other_source": 1}
        assert shadow[0]["would_drop_extra"] == 1
        # 本文・名前は log に出さない
        assert "Japan" not in json.dumps(shadow[0], ensure_ascii=False)
    else:
        assert shadow == []
