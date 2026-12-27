"""eventnews-v9-slim と discrepancy_check 分離ステップの単体テスト。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from src.eventnews import discrepancy_check, v8_gate
from src.eventnews.discrepancy_check import (
    DiscrepancyCheckOutput,
    build_discrepancy_prompt,
    check_discrepancies,
    extract_diff_candidates,
    filter_discrepancies,
    has_distinct_outlets,
)
from src.eventnews.generator import _template_name
from src.eventnews.models import MemberArticle
from src.eventnews.v8_rows import (
    SLIM_ANCHOR_MAX_CHARS,
    SLIM_ANCHOR_MIN_CHARS,
    SLIM_EVENT_NEWS_MAX_TOKENS,
    SLIM_FACTS_MAX,
    SLIM_UNKNOWNS_MAX,
    DiscrepancyV8,
    EventNewsDraftV9Slim,
    FactRowV8,
)
from src.tools.model_tiers import Step
from src.tools.n20_flags import eventnews_split_discrepancy_on
from src.tools.task_prefix import with_task_prefix


@pytest.fixture(autouse=True)
def _legacy_flag_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", "0")
    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "0")


BODY_A = (
    "Acme Corp disclosed CVE-2026-11111 on May 2. "
    "About 1,200 customers were affected according to Example News."
)
BODY_B = (
    "Other Wire reported CVE-2026-22222 on May 5. "
    "Roughly 3,400 customers were affected, Acme Corp denied any further loss."
)


def _member(
    article_id: str,
    outlet: str,
    body: str,
    *,
    entities: frozenset[tuple[str, str]] = frozenset(),
    summary: str = "",
) -> MemberArticle:
    return MemberArticle(
        article_id=article_id,
        title=f"Title {article_id}",
        url=f"https://example.com/{article_id}",
        feed_title=outlet,
        feed_url=f"https://example.com/{outlet}.xml",
        host="example.com",
        importance="high",
        category="cyber",
        status="ok",
        anchor_ts=datetime(2026, 5, 10, 1, 0, tzinfo=UTC),
        summary=summary or body[:80],
        body=body,
        entities=entities,
    )


def test_split_flag_requires_subject(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", "0")
    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "0")
    assert eventnews_split_discrepancy_on() is False
    assert _template_name() == "eventnews/refine_v7.j2"

    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "1")
    assert eventnews_split_discrepancy_on() is False

    monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", "1")
    assert eventnews_split_discrepancy_on() is True
    assert _template_name() == "eventnews/refine_v9_slim.j2"


def test_v9_slim_schema_limits_and_no_discrepancies() -> None:
    schema = EventNewsDraftV9Slim.model_json_schema()
    props = schema["properties"]
    assert "discrepancies" not in props
    assert props["facts"]["maxItems"] == SLIM_FACTS_MAX == 25
    assert props["unknowns"]["maxItems"] == SLIM_UNKNOWNS_MAX == 10
    assert SLIM_EVENT_NEWS_MAX_TOKENS == 8192
    assert set(schema["required"]) == set(EventNewsDraftV9Slim.model_fields)


def test_v9_slim_gate_allows_12_to_160_anchors_and_dedups_unknowns() -> None:
    short_anchor = "1,200 customers"  # 15 chars: v9-slim (12..160) OK, v8 (20..120) NG
    assert SLIM_ANCHOR_MIN_CHARS <= len(short_anchor) < 20
    long_anchor = BODY_A + " " + "x" * 25
    body_ext = BODY_A + " " + "x" * 25
    assert 120 < len(long_anchor) <= SLIM_ANCHOR_MAX_CHARS
    fact_short = FactRowV8(
        text="同紙によると 1,200 顧客が影響を受けた。",
        source_index=1,
        paragraph=1,
        section="scope",
        anchor=short_anchor,
        subject="",
        date="",
        date_role="",
    )
    fact_long = fact_short.model_copy(update={"anchor": long_anchor})
    draft = EventNewsDraftV9Slim(
        headline="h",
        bluf="b",
        facts=[fact_short, fact_long],
        unknowns=[f"未確認項目 {i}" for i in range(12)] + ["未確認項目 0"],
    )
    prompt = f"[1] **T** (Example News, 2026-05-10T01:00:00+00:00)\n  {body_ext}\n"
    res = v8_gate.apply_v9_slim_gate(draft, v8_gate.prompt_members(prompt), None, drop=True)
    assert res.dropped == 0
    assert len(res.draft.facts) == 2
    assert res.draft.discrepancies == []
    assert len(res.draft.unknowns) == SLIM_UNKNOWNS_MAX
    assert len(set(res.draft.unknowns)) == SLIM_UNKNOWNS_MAX


def test_has_distinct_outlets() -> None:
    a = _member("a", "Example News", BODY_A)
    b_same = _member("b", "example-news", BODY_B)
    c_diff = _member("c", "Other Wire", BODY_B)
    assert has_distinct_outlets([a]) is False
    assert has_distinct_outlets([a, b_same]) is False
    assert has_distinct_outlets([a, c_diff]) is True


def test_extract_diff_candidates_finds_qty_date_cve_entity() -> None:
    a = _member("a", "Example News", BODY_A, entities=frozenset({("victim_org", "acme")}))
    b = _member(
        "b",
        "Other Wire",
        BODY_B,
        entities=frozenset({("victim_org", "beta")}),
    )
    cands = extract_diff_candidates([a, b])
    assert any("1200" in q or "3400" in q for q in cands.quantity_diffs)
    assert "05-02" in cands.date_diffs and "05-05" in cands.date_diffs
    assert "CVE-2026-11111" in cands.cve_diffs and "CVE-2026-22222" in cands.cve_diffs
    assert any("acme" in e for e in cands.entity_diffs)
    prompt = build_discrepancy_prompt([a, b])
    assert "要旨:" in prompt and "抜粋:" in prompt and "CVE 記載差候補:" in prompt


def test_filter_discrepancies_accepts_short_slim_anchor_and_drops_same_outlet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "1")
    a = _member("a", "Example News", BODY_A)
    b = _member("b", "Other Wire", BODY_B)
    valid = DiscrepancyV8(
        text="影響顧客数が 1,200 件と 3,400 件で食い違う。",
        kind="conflict",
        source_a=1,
        anchor_a="1,200 customers",  # 15 chars
        source_b=2,
        anchor_b="3,400 customers",  # 15 chars
        subject="",
        paragraph=1,
        section="what",
    )
    texts = {1: BODY_A, 2: BODY_B}
    kept, dropped, _counts = filter_discrepancies([valid], [a, b], texts)
    assert dropped == 0 and len(kept) == 1
    assert kept[0].source_index == 1

    b_same = _member("b", "Example-News", BODY_B)
    kept2, dropped2, counts2 = filter_discrepancies([valid], [a, b_same], texts)
    assert kept2 == [] and dropped2 == 1 and counts2.get("same_outlet") == 1


def test_check_discrepancies_skips_single_article_and_runs_for_two_outlets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "1")
    a = _member("a", "Example News", BODY_A)
    b = _member("b", "Other Wire", BODY_B)
    calls: list[str] = []

    class _FakeLLM:
        model = "kuebiko-sft:n21b"

        async def generate_structured(self, prompt: str, schema: Any, **kw: Any) -> Any:
            calls.append(prompt)
            assert schema is DiscrepancyCheckOutput
            return DiscrepancyCheckOutput(
                discrepancies=[
                    DiscrepancyV8(
                        text="被害件数が 1,200 件と 3,400 件で食い違う。",
                        kind="conflict",
                        source_a=1,
                        anchor_a="About 1,200 customers were affected",
                        source_b=2,
                        anchor_b="Roughly 3,400 customers were affected",
                        subject="",
                        paragraph=1,
                        section="what",
                    )
                ]
            )

    llm: Any = _FakeLLM()
    assert asyncio.run(check_discrepancies([a], llm)) == []
    assert calls == []
    assert asyncio.run(check_discrepancies([a, a], llm)) == []
    assert calls == []

    res = asyncio.run(check_discrepancies([a, b], llm))
    assert len(calls) == 1 and len(res) == 1
    assert discrepancy_check.DISCREPANCY_CHECK_MAX_TOKENS == 2048


def _conflict_and_absence_rows() -> list[DiscrepancyV8]:
    conflict = DiscrepancyV8(
        text="影響顧客数が 1,200 件と 3,400 件で食い違う。",
        kind="conflict",
        source_a=1,
        anchor_a="1,200 customers",
        source_b=2,
        anchor_b="3,400 customers",
        subject="",
        paragraph=1,
        section="what",
    )
    absence = DiscrepancyV8(
        text="どの記事も侵入経路を特定していない。",
        kind="absence",
        source_a=0,
        anchor_a="1,200 customers",
        source_b=0,
        anchor_b="",
        subject="",
        paragraph=1,
        section="what",
    )
    return [conflict, absence]


def test_filter_discrepancies_drops_conflict_rows_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.delenv("EVENTNEWS_CONFLICT_ROWS", raising=False)
    members = [_member("a", "Example News", BODY_A), _member("b", "Other Wire", BODY_B)]

    # Act
    kept, dropped, counts = filter_discrepancies(
        _conflict_and_absence_rows(), members, {1: BODY_A, 2: BODY_B}
    )

    # Assert
    assert [row.source_index for row in kept] == [0]
    assert dropped == 1
    assert counts == {"conflict_frozen": 1}


def test_filter_discrepancies_keeps_conflict_rows_when_flag_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "1")
    members = [_member("a", "Example News", BODY_A), _member("b", "Other Wire", BODY_B)]

    # Act
    kept, dropped, counts = filter_discrepancies(
        _conflict_and_absence_rows(), members, {1: BODY_A, 2: BODY_B}
    )

    # Assert
    assert sorted(row.source_index for row in kept) == [0, 1]
    assert dropped == 0
    assert "conflict_frozen" not in counts


def test_discrepancy_check_prefix_only_for_n21b(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SFT_TASK_PREFIX_MODELS", "kuebiko-sft:n21b,kuebiko-sft:n21b_dpo")
    assert with_task_prefix("x", Step.DISCREPANCY_CHECK, "kuebiko-sft:n20rd") == "x"
    assert with_task_prefix("x", Step.DISCREPANCY_CHECK, "kuebiko-sft:n21a11") == "x"
    assert (
        with_task_prefix("x", Step.DISCREPANCY_CHECK, "kuebiko-sft:n21b")
        == "[task: discrepancy_check]\nx"
    )
    assert (
        with_task_prefix("x", Step.DISCREPANCY_CHECK, "kuebiko-sft:n21b_dpo")
        == "[task: discrepancy_check]\nx"
    )
