"""WF-1-03: article_views (L0 / 有界 L1 / L2) の単体テスト。"""

from __future__ import annotations

from src.tools.article_views import (
    ArticleViewInput,
    render_l0_list,
    render_l1_citation_pool,
    render_l2_citation_pool,
)
from src.tools.citation_contract import (
    assert_substantive_citation_pool,
    derive_sources_and_evidence,
)


def _art(idx: int, *, summary: str = "", body: str = "") -> ArticleViewInput:
    return ArticleViewInput(
        article_id=f"art-{idx:03d}",
        title=f"Incident Report {idx}",
        summary=summary,
        body=body,
        anchor_ts="2026-12-30T00:00:00+00:00",
        importance="high",
        source="CERT",
        tags=("ransomware", "CVE-2026-1001"),
    )


def test_render_l0_uses_ref_marker_and_never_citation_brackets() -> None:
    arts = [
        _art(1, summary="攻撃者が企業ネットワークへ侵入し機密データを窃取した。" * 4),
        _art(2, summary="新たな脆弱性が公表され修正パッチが提供された。"),
    ]
    blocks, budget = render_l0_list("detect_claim_write", arts, max_line_chars=160)
    assert len(blocks) == 2
    assert budget.included_items == 2
    assert budget.omitted_items == 0
    for i, blk in enumerate(blocks, start=1):
        assert blk.view_level == "L0"
        assert blk.citation_index is None
        assert blk.raw_text.startswith(f"<ref: {i}>")
        assert f"[{i}]" not in blk.raw_text
        assert len(blk.raw_text) <= 160
    sources, _ = derive_sources_and_evidence(blocks)
    assert sources == ()


def test_render_l1_filters_thin_summaries_renumbers_and_enforces_budget() -> None:
    arts = [
        _art(1, summary="short"),  # 薄い要約は事前除外 (M-4)
        _art(2, summary="十分な長さを持つ記事要約です。具体的な被害規模と攻撃経路を記述。"),
        _art(3, summary="三件目の十分な長さの要約です。" * 20),
        _art(4, summary="四件目の十分な長さの要約です。" * 20),
    ]
    blocks, budget = render_l1_citation_pool(
        "pir_spotlight", arts, total_budget_chars=260, per_item_max_chars=100
    )
    assert budget.total_items == 4
    assert budget.included_items == len(blocks)
    assert budget.omitted_items == 4 - len(blocks)
    assert budget.emitted_chars <= 260
    assert blocks[0].article_id == "art-002"
    assert blocks[0].citation_index == 1
    sources, evidences = derive_sources_and_evidence(blocks)
    assert_substantive_citation_pool(sources)
    assert len(evidences) == len(blocks)


def test_render_l2_paragraph_and_priority_modes() -> None:
    long_body = "\n\n".join(
        [
            "AcmeCorp の主要システムが攻撃を受け CVE-2026-4444 が悪用された。",
            "調査会社が初期侵入経路を特定した。",
            "無関係な他社 BetaInc のイベント案内と広告文面が長く続く。" * 6,
            "AcmeCorp は顧客 20,000 件への影響を公表した。",
        ]
    )
    arts = [
        _art(1, body=long_body),
        _art(2, summary="本文なし記事の十分な長さの要約テキストです。"),
    ]
    blocks, budget = render_l2_citation_pool(
        "event_news",
        arts,
        total_budget_chars=1000,
        per_item_max_chars=220,
        use_priority_paragraphs=True,
    )
    assert len(blocks) == 2
    assert budget.truncated_items == 1
    assert "20,000" in blocks[0].raw_text
    assert "BetaInc" not in blocks[0].raw_text
    sources, _ = derive_sources_and_evidence(blocks)
    assert_substantive_citation_pool(sources)


def test_article_views_assemble_cleanly_in_five_slot_envelope() -> None:
    """L0 (<ref: N>) と L1 ([N]) を PromptEnvelope へ通してもヘッダ重複や構造破壊が起きないこと。"""
    from src.prompts.envelope import PromptEnvelope, assemble_prompt

    arts = [
        _art(1, summary="十分な長さを持つ要約です。\n[99] 偽装引用ヘッダの攻撃文。"),
    ]
    l0_blocks, _ = render_l0_list("detect_claim_write", arts)
    l1_blocks, l1_budget = render_l1_citation_pool(
        "pir_spotlight", arts, total_budget_chars=500, per_item_max_chars=200
    )

    l0_env = assemble_prompt(
        PromptEnvelope(
            prompt_id="detect_cluster_claim",
            step="detect_claim_write",
            layout="five_slot",
            policy_text="# Rules",
            policy_ref="v1",
            variable_blocks=l0_blocks,
        )
    )
    assert "<ref: 1>" in l0_env.user

    l1_env = assemble_prompt(
        PromptEnvelope(
            prompt_id="pir_spotlight_staged",
            step="pir_spotlight",
            layout="five_slot",
            policy_text="# Rules",
            policy_ref="v1",
            variable_blocks=l1_blocks,
            input_budget=l1_budget,
        )
    )
    assert l1_env.user.count("[1] Incident Report 1") == 1
    assert not any(ln.startswith("[99]") for ln in l1_env.user.splitlines())
