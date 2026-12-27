"""総括の旗 (SYNTHESIS_OVERALL_ASSESSMENT): 0 は不変・shadow は記録のみ・1 は見出しの置換。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.storage.records import StatusSynthesisRecord
from src.storage.repo_judgment_attrs import JudgmentAttrs
from src.synthesis.grounded import overall_history, overall_render
from src.synthesis.grounded.estimate import Estimate, estimate_to_dict
from src.synthesis.grounded.overall_inputs import StandingMove
from src.synthesis.grounded.overall_render import (
    BREAKDOWN_PREFIX,
    SHADOW_DIR_ENV,
    WireOverall,
    apply_overall_assessment,
    build_prompt,
    compute_inputs,
    generate_overall,
)
from src.synthesis.grounded.patterns import build_patterns
from tests.unit.synthesis_pattern_fixtures import BREACH, JP, attrs, j


@pytest.fixture(autouse=True)
def _legacy_flag_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNTHESIS_OVERALL_ASSESSMENT", "0")


START = datetime(2026, 11, 26, 15, 0, tzinfo=UTC)
LABEL = "2026-11-27 00:00 〜 2026-11-27 19:30 JST"


def _est(start: datetime = START, n: int = 3) -> Estimate:
    js = tuple(j(f"s-{start.day}-{i}", f"アルファ{i}社で顧客情報が漏えいした。") for i in range(n))
    return Estimate("daily", start, start + timedelta(hours=19.5), js, model="fake")


def _attrs(est: Estimate) -> dict[str, JudgmentAttrs]:
    return {x.id: attrs(countries=JP, kinds=BREACH) for x in est.judgments}


def _record(est: Estimate, headline: str = "現行の見出し。") -> StatusSynthesisRecord:
    return StatusSynthesisRecord(
        period_type="daily",
        period_start=est.period_start,
        period_end=est.period_end,
        headline=headline,
        weight_section="【日本の侵害・情報漏えい】文",
        chain_section="",
        cog_section="",
        spillover_section="",
        pir_section="",
        axes_evidence="{}",
        tradecraft=json.dumps({"grounded_estimate": estimate_to_dict(est)}, ensure_ascii=False),
    )


class _Repo:
    def __init__(self, records: list[StatusSynthesisRecord]) -> None:
        self.records = records

    def list_synthesis(self, *, period_type: str, limit: int = 12) -> list[StatusSynthesisRecord]:
        return sorted(self.records, key=lambda r: r.period_start, reverse=True)[:limit]

    def get_judgment_attrs(
        self, situation_ids: Any, *, since: datetime, until: datetime
    ) -> dict[str, JudgmentAttrs]:
        return {sid: attrs(countries=JP, kinds=BREACH) for sid in situation_ids}


GOOD = WireOverall(
    pattern_note="顧客情報の流出を伴う事案が中心だった。",
    entity_note="",
    japan_note="日本では委託先や認証基盤の管理を確認すべきである。",
)


ON_TEXT = (
    "今期は動いた事案 3 件のうち、日本の侵害・情報漏えいが 3 件で最も多かった"
    " (帰属・見立ての確度中央値: 中確度)。"
    + GOOD.pattern_note
    + "前期間 (3 件) と比べ件数の差は小さく、傾向とは言えない。"
    + "日本では 3 件の事案が動いた。"
    + "常設の問い「日本の組織への攻撃は悪化しているか」の記録を更新 (中確度): 答え。"
    + GOOD.japan_note
)


class _LLM:
    model = "fake-n"

    def __init__(self, out: WireOverall | None = GOOD, *, fail: bool = False) -> None:
        self.out = out
        self.fail = fail
        self.prompts: list[str] = []

    async def generate_structured(self, prompt: str, schema: type, **_kw: Any) -> Any:
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("boom")
        return self.out


@pytest.fixture(autouse=True)
def _no_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    move = StandingMove("日本の組織への攻撃は悪化しているか", "強まった", "理由", "中確度", "答え")
    monkeypatch.setattr(overall_history, "load_standing", lambda **_kw: ((move,), 9))
    monkeypatch.setattr(overall_render, "record_generation_input", lambda **_kw: None)
    monkeypatch.setenv(SHADOW_DIR_ENV, str(tmp_path / "shadow"))


async def _apply(
    llm: _LLM, *, with_attrs: bool = True
) -> tuple[StatusSynthesisRecord, StatusSynthesisRecord]:
    prev = _est(START - timedelta(days=1), n=3)
    est = _est()
    record = _record(est)
    out = await apply_overall_assessment(
        record=record,
        llm=llm,  # type: ignore[arg-type]
        est=est,
        attrs=_attrs(est) if with_attrs else None,
        repo=_Repo([_record(prev)]),
        period_label=LABEL,
    )
    return record, out


@pytest.mark.asyncio
async def test_flag_off_returns_the_same_record_without_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SYNTHESIS_OVERALL_ASSESSMENT", "0")
    llm = _LLM()
    record, out = await _apply(llm)
    assert out is record
    assert llm.prompts == []


@pytest.mark.asyncio
async def test_shadow_keeps_delivery_and_appends_jsonl(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SYNTHESIS_OVERALL_ASSESSMENT", "shadow")
    record, out = await _apply(_LLM())
    assert out is record
    rows = [
        json.loads(line)
        for f in (tmp_path / "shadow").glob("*.jsonl")
        for line in f.read_text("utf-8").splitlines()
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["delivered_headline"] == "現行の見出し。"
    assert row["assessment"]["overall"].startswith("今期は動いた事案 3 件のうち、")
    assert row["inputs"]["comparable"] is True
    assert row["replaced"] == {}
    assert row["on_headline"] == ON_TEXT
    assert str(row["on_weight_section"]).startswith(BREAKDOWN_PREFIX)
    assert len(row["judge_input"]) == 3 and row["judge_input"][0]["claim"]
    assert len(row["history_starts"]) == 1


@pytest.mark.asyncio
async def test_on_replaces_headline_and_moves_counts_to_breakdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SYNTHESIS_OVERALL_ASSESSMENT", "1")
    _, out = await _apply(_LLM())
    assert out.headline == ON_TEXT
    assert out.weight_section.startswith(f"{BREAKDOWN_PREFIX}日本の侵害・情報漏えい 3 件。")
    assert out.weight_section.endswith("【日本の侵害・情報漏えい】文")


@pytest.mark.asyncio
async def test_on_llm_failure_uses_deterministic_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNTHESIS_OVERALL_ASSESSMENT", "1")
    _, out = await _apply(_LLM(fail=True))
    assert out.headline.startswith("今期は動いた事案 3 件のうち、日本の侵害・情報漏えいが 3 件")
    assert "日本では 3 件の事案が動いた" in out.headline


@pytest.mark.asyncio
async def test_without_pattern_attrs_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNTHESIS_OVERALL_ASSESSMENT", "1")
    llm = _LLM()
    record, out = await _apply(llm, with_attrs=False)
    assert out is record and llm.prompts == []


@pytest.mark.asyncio
async def test_internal_failure_keeps_record(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNTHESIS_OVERALL_ASSESSMENT", "1")

    def boom(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError("db")

    monkeypatch.setattr(overall_history, "load_history", boom)
    record, out = await _apply(_LLM())
    assert out is record


def _inputs() -> Any:
    est = _est()
    a = _attrs(est)
    prev = _est(START - timedelta(days=1), n=8)
    from src.synthesis.grounded.overall_inputs import snapshot

    hist = (
        snapshot(
            prev.judgments, _attrs(prev), period_start=prev.period_start, period_end=prev.period_end
        ),
    )
    return compute_inputs(
        est=est,
        attrs=a,
        plan=build_patterns(est.judgments, a),
        history=hist,
        standing=(),
        standing_total=9,
        period_label=LABEL,
    )


def test_prompt_uses_qualitative_only_contract_without_count_tables() -> None:
    prompt = build_prompt(_inputs())
    assert "件数の比較" not in prompt
    assert "→ 判定:" not in prompt
    assert "全体の確度" not in prompt
    assert "言い切りの強さは「中確度」に合わせる" in prompt
    assert (
        '出力は JSON のみ: {"pattern_note": str, "entity_note": str, "japan_note": str}' in prompt
    )
    assert 'entity_note: 必ず "" にする。' in prompt
    assert "## 日本の事案" in prompt


def test_prompt_requires_qualitative_constraints() -> None:
    prompt = build_prompt(_inputs())
    assert "定性メモ」だけを書きます" in prompt
    assert "件数（「N件」）・順位（「最も多い」「最多」）" in prompt


@pytest.mark.asyncio
async def test_empty_entities_and_japan_cases_suppress_filler_notes() -> None:
    from dataclasses import replace

    inp = replace(_inputs(), entities=(), japan_cases=())
    llm = _LLM(
        WireOverall(
            pattern_note="顧客情報の流出を伴う事案が中心だった。",
            entity_note="委託先の管理が問われる事案である。",
            japan_note="日本では管理状況を確認すべきである。",
        )
    )
    res = await generate_overall(llm=llm, inp=inp, product_id="x")  # type: ignore[arg-type]
    assert res.texts.overall_note == "顧客情報の流出を伴う事案が中心だった。"
    assert "委託先の管理が問われる事案である" not in res.texts.change
    assert "日本では管理状況を確認すべきである" not in res.texts.japan
    assert res.texts.replaced == {}


@pytest.mark.asyncio
async def test_no_cases_skips_llm() -> None:
    from dataclasses import replace

    from src.synthesis.grounded.overall_inputs import classify

    inp = replace(_inputs(), total=classify("動いた事案の総数", 0, 3))
    llm = _LLM()
    res = await generate_overall(llm=llm, inp=inp, product_id="x")  # type: ignore[arg-type]
    assert not res.llm_called and llm.prompts == []
    assert res.texts.text.startswith("今期は動いた事案が無かった。")
    assert "確度" not in res.texts.text


@pytest.mark.asyncio
async def test_on_persists_overall_assessment_in_tradecraft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SYNTHESIS_OVERALL_ASSESSMENT", "1")
    _, out = await _apply(_LLM())
    tc = json.loads(out.tradecraft)
    assert "grounded_estimate" in tc
    ov = tc["overall_assessment"]
    assert ov["version"] == 1
    assert ov["confidence"] == "moderate"
    assert ov["total"] == 3
    assert ov["japan"] == 3
    assert ov["top_patterns"] == [{"label": "日本の侵害・情報漏えい", "count": 3, "s3": 0}]
    assert ov["pattern_note"] == GOOD.pattern_note
    assert ov["entity_note"] == ""
    assert ov["japan_note"] == GOOD.japan_note
    assert len(ov["standing_moves"]) == 1
    assert ov["standing_moves"][0]["confidence"] == "moderate"


def test_actor_names_resolve_canonical_label() -> None:
    from src.synthesis.grounded.overall_inputs import _entity_label

    cat, label = _entity_label("actor:dprk_rgb", {}, {"dprk_rgb": "DPRK RGB"})
    assert (cat, label) == ("actor", "DPRK RGB")
    cat2, label2 = _entity_label("actor:RTCGnaw", {}, {"dprk_rgb": "DPRK RGB"})
    assert (cat2, label2) == ("actor", "RTCGnaw")
