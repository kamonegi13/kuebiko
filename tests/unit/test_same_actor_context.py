"""P3-01: same_actor_context (VerifiedGraphEdge) と pattern/overall 関門接続テスト。"""

from __future__ import annotations

import pytest

from src.eventnews.relations import DerivedRelation
from src.graph.same_actor_context import (
    BLOCK_HEADING,
    MAX_CHARS,
    MAX_EDGES,
    VerifiedGraphEdge,
    format_same_actor_context,
    graph_edge_grounding_texts,
    select_same_actor_edges,
)
from src.synthesis.grounded.overall_gates import gate_note
from src.synthesis.grounded.overall_inputs import CountDelta, OverallInputs
from src.synthesis.grounded.pattern_case import PatternCase
from src.synthesis.grounded.pattern_gates import COUNT_KEYS, gate_field


def _rel(a: str, b: str, rel_type: str, actor: str, cos: str = "0.75") -> DerivedRelation:
    return DerivedRelation(
        a=a,
        b=b,
        rel_type=rel_type,
        basis=(f"actor:{actor}",),
        extra={"cos": cos},
    )


def test_verified_graph_edge_rejects_non_same_actor() -> None:
    with pytest.raises(ValueError, match="same_actor"):
        VerifiedGraphEdge(
            edge_type="incident",  # type: ignore[arg-type]
            actor_id="apt29",
            actor_name="APT29",
            source_item_id="e1",
            target_item_id="e2",
            target_headline="テスト",
            target_reported_at="2026-12-01",
        )


def test_select_same_actor_edges_filters_types_dedups_and_caps_at_8() -> None:
    rels: list[DerivedRelation] = [
        _rel("own1", "inc1", "incident", "apt29"),
        _rel("own1", "lin1", "lineage", "apt29"),
        _rel("own1", "own2", "same_actor", "apt29"),  # 同一窓内は除外
    ]
    headlines: dict[str, str] = {"inc1": "x", "lin1": "y", "own2": "z"}
    reported: dict[str, str] = {}
    for i in range(12):
        tid = f"past{i:02d}"
        rels.append(_rel("own1", tid, "same_actor", "apt29", cos=f"0.{70 + i % 10}"))
        headlines[tid] = f"APT29 による過去侵害事案 {i}"
        reported[tid] = f"2026-11-{10 + i:02d}"
    # 重複 (same actor + same target)
    rels.append(_rel("own2", "past11", "same_actor", "apt29", cos="0.80"))

    edges = select_same_actor_edges(
        ["own1", "own2"],
        {"own1": rels, "own2": rels[-1:]},
        headlines=headlines,
        reported_at=reported,
        actor_name=lambda aid: aid.upper(),
    )

    assert len(edges) == MAX_EDGES
    assert all(e.edge_type == "same_actor" for e in edges)
    assert all(e.target_item_id not in {"inc1", "lin1", "own1", "own2"} for e in edges)
    # 最新日付が先頭
    assert edges[0].target_item_id == "past11"
    assert edges[0].actor_name == "APT29"


def test_format_same_actor_context_respects_budget_and_empty_returns_empty() -> None:
    assert format_same_actor_context([]) == ""
    edges = [
        VerifiedGraphEdge(
            edge_type="same_actor",
            actor_id=f"a{i}",
            actor_name=f"Actor{i}",
            source_item_id="own1",
            target_item_id=f"t{i}",
            target_headline="長めの過去事象見出しテキスト" * 6,
            target_reported_at=f"2026-11-{10 + i:02d}",
            target_country="JP",
            target_sector="energy",
        )
        for i in range(8)
    ]
    text = format_same_actor_context(edges, max_chars=MAX_CHARS)
    assert text.startswith(BLOCK_HEADING)
    assert len(text) <= MAX_CHARS


def test_pattern_gate_allows_graph_grounding_but_never_relaxes_wording() -> None:
    case = PatternCase(
        judgment_ids=("J1",),
        title="AlphaCorp への侵害事案",
        claims=("AlphaCorp のサーバへ不正アクセスが確認された。",),
        delta_type="new",
        confidence="moderate",
        is_s3=False,
        is_japan=True,
        case_id="C1",
        names=("AlphaCorp",),
    )
    edge = VerifiedGraphEdge(
        edge_type="same_actor",
        actor_id="apt29",
        actor_name="APT29",
        source_item_id="e1",
        target_item_id="e_old",
        target_headline="BetaGrid への過去の侵入",
        target_reported_at="2026-10-15",
    )
    edge_texts = graph_edge_grounding_texts([edge])

    # 1. graph_edge_texts 無しでは BetaGrid が grounding_violation で落ちる
    c1 = dict.fromkeys(COUNT_KEYS, 0)
    assert (
        gate_field(
            "AlphaCorp の事案では過去の BetaGrid 事案と同じ APT29 が挙がっている。",
            cases=[case],
            patterns=[],
            max_sentences=2,
            counts=c1,
        )
        is None
    )
    assert c1["grounding_replaced"] == 1

    # 2. graph_edge_texts 付きでは grounding_violation のみ通過
    c2 = dict.fromkeys(COUNT_KEYS, 0)
    passed = gate_field(
        "AlphaCorp の事案では過去の BetaGrid 事案と同じ APT29 が挙がっている。",
        cases=[case],
        patterns=[],
        max_sentences=2,
        counts=c2,
        graph_edge_texts=edge_texts,
    )
    assert passed is not None and c2["grounding_replaced"] == 0

    # 3. 経路語・頻度語 (wording_violation) は graph_edge_texts に含まれても絶対に緩めない
    edge_with_route = VerifiedGraphEdge(
        edge_type="same_actor",
        actor_id="apt29",
        actor_name="APT29",
        source_item_id="e1",
        target_item_id="e_old2",
        target_headline="委託先経由の相次ぐ侵害",
        target_reported_at="2026-10-15",
    )
    c3 = dict.fromkeys(COUNT_KEYS, 0)
    rejected = gate_field(
        "AlphaCorp は委託先経由で侵害された。",
        cases=[case],
        patterns=[],
        max_sentences=2,
        counts=c3,
        graph_edge_texts=graph_edge_grounding_texts([edge_with_route]),
    )
    assert rejected is None and c3["wording_replaced"] == 1


def test_overall_gate_note_allows_graph_edge_grounding() -> None:
    inp = OverallInputs(
        period_type="daily",
        period_label="2026-12-30",
        comparable=True,
        previous_note="",
        history_windows=7,
        total=CountDelta("全体", 1, 1, "flat", False),
        keys=(),
        s3=CountDelta("S3", 0, 0, "flat", False),
        japan=CountDelta("日本", 1, 1, "flat", False),
        patterns=(),
        s3_cases=("AlphaCorp 侵害事案",),
        japan_cases=("AlphaCorp 侵害事案",),
        japan_s3=0,
        entities=(),
        standing=(),
        standing_total=0,
        confidence="中確度",
        small_sample=True,
        s3_details=("AlphaCorp への侵入が確認された。",),
        japan_details=("AlphaCorp への侵入が確認された。",),
    )
    edge = VerifiedGraphEdge(
        edge_type="same_actor",
        actor_id="apt29",
        actor_name="APT29",
        source_item_id="e1",
        target_item_id="e_old",
        target_headline="BetaGrid への過去の侵入",
        target_reported_at="2026-10-15",
    )
    text = "AlphaCorp の動きは過去の BetaGrid 事案と同一主体 APT29 の継続活動として注視対象。"
    note0, reason0 = gate_note("overall", text, inp)
    assert note0 == "" and reason0 == "grounding"

    note1, reason1 = gate_note(
        "overall", text, inp, graph_edge_texts=graph_edge_grounding_texts([edge])
    )
    assert note1 == text and reason1 == ""
