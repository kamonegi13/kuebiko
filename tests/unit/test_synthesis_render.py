"""段4 narrative 射影 render のテスト。tradecraft は決定論投影、sections は制約付き LLM。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from src.synthesis.grounded import slot_render
from src.synthesis.grounded.estimate import Estimate, EvidenceItem, HypothesisScore, KeyJudgment
from src.synthesis.grounded.render import (
    project_tradecraft,
    render_record,
    render_sections,
)


def _est() -> Estimate:
    j1 = KeyJudgment(
        id="j1",
        claim="自衛隊網へのUSBマルウェア混入",
        domain="cyber_incident",
        leading_hypothesis="opportunistic_commodity",
        confidence="low",
        confidence_basis="ACH=low / source_basis=medium",
        hypotheses=(
            HypothesisScore("opportunistic_commodity", 3, 0, "leading"),
            HypothesisScore("organized_state_op", 1, 2, "viable"),
            HypothesisScore("hacktivism_influence", 0, 0, "unscored"),
        ),
        evidence=(
            EvidenceItem("a1", "victim_disclosed", "tooling_similarity", "偽造USB", "supports"),
        ),
        key_assumptions=("偽造品が広く流通",),
        missing_evidence=("窃取・C2通信の証拠",),
        indicators=("同種事案の多発",),
        adversarial_refuted=True,
        adversarial_note="標的選定の証拠があれば組織的作戦の余地",
    )
    return Estimate(
        period_type="daily",
        period_start=datetime(2026, 6, 29, tzinfo=UTC),
        period_end=datetime(2026, 6, 29, 12, tzinfo=UTC),
        judgments=(j1,),
        model="gemma4:31b",
    )


class TestProjectTradecraft:
    def test_leading_and_alternatives_and_missing(self) -> None:
        tc = project_tradecraft(_est())
        assert "USBマルウェア混入" in tc["leading_assessment"]
        assert "低確度" in tc["leading_assessment"]
        # 対立仮説 (viable) + 検証反証が alternatives に出る
        joined = " ".join(tc["alternatives"])
        assert "組織的国家作戦" in joined  # viable な対立
        assert "標的選定" in joined  # adversarial note
        assert "窃取・C2通信の証拠" in tc["missing_evidence"]
        assert tc["source_caveat"]

    def test_empty_estimate(self) -> None:
        est = Estimate(
            "daily", datetime(2026, 6, 29, tzinfo=UTC), datetime(2026, 6, 29, tzinfo=UTC), ()
        )
        tc = project_tradecraft(est)
        assert tc["leading_assessment"] == ""
        assert tc["alternatives"] == []


class _FakeLLM:
    model = "fake"

    async def generate(self, *a: Any, **k: Any) -> Any:
        raise NotImplementedError

    async def generate_structured(self, prompt: str, schema: type, **kw: Any) -> Any:
        return slot_render.WireJudgmentClauses(
            headline_clause=(
                "自衛隊網で確認された偽造USB経由のマルウェア混入は、流通経路の監視が焦点となる。"
            ),
            items=[
                slot_render.ClauseItem(
                    judgment_id="j1",
                    world_clause="自衛隊網へのUSBマルウェア混入を確認した。",
                    implication_clause="同種事案の多発に備えた監視が要る。",
                )
            ],
            watch_clause="流通経路の監視が焦点となる。",
        )


@pytest.mark.asyncio
async def test_render_sections_empty_judgments_skips_llm() -> None:
    est = Estimate(
        "daily", datetime(2026, 6, 29, tzinfo=UTC), datetime(2026, 6, 29, tzinfo=UTC), ()
    )
    sec = await render_sections(llm=_FakeLLM(), est=est, period_label="L")  # type: ignore[arg-type]
    assert "主要判定" in sec.headline


@pytest.mark.asyncio
async def test_render_record_builds_valid_record() -> None:
    rec = await render_record(llm=_FakeLLM(), est=_est(), period_label="L", article_count=5)  # type: ignore[arg-type]
    assert rec.period_type == "daily"
    assert "USB" in rec.headline
    assert rec.article_count == 5
    # tradecraft は parse 可能な JSON、leading_assessment を含む
    tc = json.loads(rec.tradecraft)
    assert "leading_assessment" in tc
    assert "低確度" in tc["leading_assessment"]


def test_project_tradecraft_merges_forecast_ctx() -> None:
    """監査 2026-07-05 P4: forecast lifecycle の tradecraft 射影 (空ハードコードの解消)。"""
    ctx = {
        "forecasts": [
            {"claim": "[X] 新たな被害公表", "horizon": "next_month", "confidence": "medium"}
        ],
        "forecast_scorecard": [{"claim": "[X] 指標Y", "verdict": "realized", "reason": "発火"}],
        "forecast_alignment": "本期間に監視指標 1 件が発火 (予測的中)。",
        "freshness_note": "追跡中の全 3 情勢に直近 7 日以内の裏付けあり。",
    }
    tc = project_tradecraft(_est(), forecast_ctx=ctx)
    assert tc["forecasts"][0]["horizon"] == "next_month"
    assert tc["forecast_scorecard"][0]["verdict"] == "realized"
    assert "発火" in tc["forecast_alignment"]
    assert tc["freshness_note"]


def test_project_tradecraft_without_ctx_keeps_empty() -> None:
    tc = project_tradecraft(_est())
    assert tc["forecasts"] == []
    assert tc["forecast_alignment"] == ""


# ---- 途中で切らずに縮める (2026-11-20、11-19 監査 P0-2) ----


def test_runaway_section_is_trimmed_at_line_boundary() -> None:
    from src.synthesis.grounded.render import _SECTION_MAX_CHARS, _collapse_runaway, _WireSections

    lines = [f"【拡大】判定{i} が動いた。含意は大きい (中確度)。" for i in range(400)]
    sections = _WireSections(headline="見出し", weight_section="\n".join(lines))
    out = _collapse_runaway(sections, period_label="w")
    assert len(out.weight_section) <= _SECTION_MAX_CHARS
    kept = out.weight_section.split("\n")[:-1]
    assert all(line in lines for line in kept)
    assert "省略" in out.weight_section.split("\n")[-1]


def test_weekly_body_cap_is_twelve() -> None:
    from src.synthesis.grounded.render import _MOVED_SECTION_MAX

    # 週次で 40 件書かせると出力上限 (10,000 トークン) に 4/4 回当たっていた
    assert _MOVED_SECTION_MAX["weekly"] == 12


def test_source_caveat_reports_event_count() -> None:
    """接地証拠の件数に事象数 (count_events) が併記される (AN-09a)。"""
    from dataclasses import replace

    from src.synthesis.grounded.estimate import EvidenceItem
    from src.synthesis.grounded.render import _source_caveat

    base = _est()
    ev1 = EvidenceItem(
        article_id="a1",
        source_tier="official",
        polarity="supports",
        attribution_basis="govt_confirmed",
        excerpt="e1",
    )
    ev2 = EvidenceItem(
        article_id="a2",
        source_tier="news",
        polarity="supports",
        attribution_basis="unattributed",
        excerpt="e2",
    )
    ev3 = EvidenceItem(
        article_id="a3",
        source_tier="news",
        polarity="supports",
        attribution_basis="unattributed",
        excerpt="e3",
    )
    j = replace(base.judgments[0], evidence=(ev1, ev2, ev3))
    est = replace(
        base,
        judgments=(j,),
        event_by_article={"a1": "ev-1", "a2": "ev-1", "a3": "ev-2"},
    )

    caveat = _source_caveat(est)

    assert "接地証拠 3 件 (2 事象)" in caveat
