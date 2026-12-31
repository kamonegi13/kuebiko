"""深掘りの要点の構造 → コードが本文を組む形 (n20 T5、旗 DEEP_DIVE_SLOT_RENDER)。LLM は fake。"""

from __future__ import annotations

import json
from typing import Any, cast

import pytest

from src.digest.recap_points import (
    RecapPoint,
    RecapPointSection,
    RecapPointsOutput,
    dropped_points,
    to_recap,
)
from src.digest.recap_render import RecapOutput

KNOWN = frozenset({"a1", "a2", "a3"})


def _out() -> RecapPointsOutput:
    return RecapPointsOutput(
        sections=[
            RecapPointSection(
                heading="境界機器の悪用が続いた" + "長" * 40,
                points=[
                    RecapPoint(text="VPN の欠陥が悪用された", article_ids=["a1"]),
                    RecapPoint(text="同じ型の侵入が 2 件報じられた。", article_ids=["a1", "a2"]),
                    RecapPoint(text="作った id だけの要点", article_ids=["zz"]),
                    RecapPoint(text="", article_ids=["a3"]),
                ],
            ),
            RecapPointSection(heading="空の節", points=[RecapPoint(text="x", article_ids=[])]),
        ]
    )


class TestToRecap:
    def test_joins_points_and_unions_ids(self) -> None:
        recap = to_recap(_out(), known_ids=KNOWN)
        assert len(recap.sections) == 1  # 根拠の無い節は落ちる
        sec = recap.sections[0]
        assert sec.body == "VPN の欠陥が悪用された。同じ型の侵入が 2 件報じられた。"
        assert sec.article_ids == ["a1", "a2"]
        assert len(sec.heading) == 40

    def test_dropped_points_counted(self) -> None:
        assert dropped_points(_out(), known_ids=KNOWN) == 3

    def test_schema_all_required(self) -> None:
        schema = RecapPointsOutput.model_json_schema()
        assert schema["required"] == ["sections"]
        assert set(schema["$defs"]["RecapPoint"]["required"]) == {"text", "article_ids"}

    def test_shape_passes_the_n20_training_gate(self) -> None:
        import importlib.util
        from pathlib import Path

        spec = importlib.util.spec_from_file_location(
            "sft_gate_n20_schemas", Path("scripts/training/sft_gate_n20_schemas.py")
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        from src.digest import llm_digest
        from src.digest.recap_points import TEMPLATE_V3

        user = llm_digest._render_prompt(
            TEMPLATE_V3, candidates=[_cand("a1"), _cand("a2")], period_label="p"
        )
        good = RecapPointsOutput(
            sections=[
                RecapPointSection(
                    heading="見出し",
                    points=[RecapPoint(text="要点の本文。" * 80, article_ids=["a1", "a2"])],
                )
            ]
        )
        assert mod.schema_errors_deep_dive(json.loads(good.model_dump_json()), user) == []


def _cand(article_id: str) -> Any:
    from src.digest.db_filter import DigestCandidate

    return DigestCandidate(
        article_id=article_id,
        title=f"題 {article_id}",
        url=f"https://kuebiko.example/{article_id}",
        feed_title="Feed",
        summary="要約",
        importance="high",
        category="apt",
        posted_channel="watch",
        dedup_key=None,
        created_at="2026-10-20T00:00:00Z",
        discord_channel_id=None,
        discord_message_id=None,
    )


class _LLM:
    model = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, type]] = []

    async def generate_structured(self, *, prompt: str, schema: type, **_kw: Any) -> Any:
        from src.digest.recap_points import GuardedRecapPointsOutput

        self.calls.append((prompt, schema))
        if schema in (RecapPointsOutput, GuardedRecapPointsOutput):
            return schema.model_validate(
                {
                    "sections": [
                        {
                            "heading": "節",
                            "points": [
                                {"text": "あ" * 300, "article_ids": ["a1", "a2"]},
                                {"text": "い" * 300, "article_ids": ["a1", "a2"]},
                            ],
                        }
                    ]
                }
            )
        from src.digest.recap_render import RecapSection

        return RecapOutput(
            sections=[RecapSection(heading="旧", body="い" * 600, article_ids=["a1", "a2"])]
        )


async def _run(llm: _LLM, template: str = "digest/weekly_recap.j2") -> str:
    from src.digest import llm_digest

    return await llm_digest.generate_digest(
        llm=cast(Any, llm),
        candidates=[_cand("a1"), _cand("a2")],
        template_name=template,
        period_label="P",
    )


@pytest.mark.asyncio
async def test_on_uses_points_and_code_renders() -> None:
    from src.digest.recap_points import GuardedRecapPointsOutput

    llm = _LLM()
    md = await _run(llm)
    assert [s for _, s in llm.calls] == [GuardedRecapPointsOutput]
    assert '"points"' in llm.calls[0][0]
    assert "## 📌 節" in md and "https://kuebiko.example/a2" in md


@pytest.mark.asyncio
async def test_flag_ignored_for_other_templates(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.digest import llm_digest

    monkeypatch.setattr(llm_digest, "_render_prompt", lambda *a, **k: "PROMPT")
    llm = _LLM()
    await _run(llm, template="digest/other.j2")
    assert [s for _, s in llm.calls] == [RecapOutput]


def test_repetition_detection_helpers() -> None:
    from src.digest.recap_points import has_point_repetition, repeated_article_id_points

    dup_ids = RecapPointsOutput(
        sections=[
            RecapPointSection(
                heading="節",
                points=[RecapPoint(text="要点", article_ids=["a1", "a1", "a1"])],
            )
        ]
    )
    assert repeated_article_id_points(dup_ids) == 1
    assert has_point_repetition(dup_ids) is True

    dup_text = RecapPointsOutput(
        sections=[
            RecapPointSection(
                heading="節",
                points=[RecapPoint(text="同じ要点", article_ids=["a1"])] * 3,
            )
        ]
    )
    assert repeated_article_id_points(dup_text) == 0
    assert has_point_repetition(dup_text) is True

    clean = RecapPointsOutput(
        sections=[
            RecapPointSection(
                heading="節",
                points=[RecapPoint(text="要点1", article_ids=["a1", "a2", "a1"])],
            )
        ]
    )
    assert has_point_repetition(clean) is False


@pytest.mark.asyncio
async def test_point_sections_retries_on_article_id_loop_with_higher_temp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.digest import llm_digest

    monkeypatch.setattr(llm_digest, "digest_deep_dive_cap_guard_enabled", lambda: False)

    bad = RecapPointsOutput(
        sections=[
            RecapPointSection(
                heading="節",
                points=[RecapPoint(text="あ" * 100, article_ids=["a1"] * 5)],
            )
        ]
    )
    good = RecapPointsOutput(
        sections=[
            RecapPointSection(
                heading="節1",
                points=[RecapPoint(text="あ" * 200, article_ids=["a1"])],
            ),
            RecapPointSection(
                heading="節2",
                points=[RecapPoint(text="い" * 200, article_ids=["a2"])],
            ),
        ]
    )
    temps: list[float] = []

    class _LoopLLM:
        async def generate_structured(self, *, temperature: float, **_kw: Any) -> RecapPointsOutput:
            temps.append(temperature)
            return bad if len(temps) == 1 else good

    recap = await llm_digest._generate_point_sections(
        cast(Any, _LoopLLM()),
        "PROMPT",
        max_tokens=4000,
        think=False,
        known_ids=KNOWN,
        point_sources={},
    )
    assert temps == [llm_digest.DIGEST_TEMPERATURE, llm_digest.DIGEST_TEMPERATURE + 0.2]
    assert len(recap.sections) == 2


@pytest.mark.asyncio
async def test_point_sections_retries_once_on_structured_output_error() -> None:
    from src.digest import llm_digest
    from src.tools.llm_client import LLMStructuredOutputError

    good = RecapPointsOutput(
        sections=[
            RecapPointSection(
                heading="節",
                points=[RecapPoint(text="あ" * 100, article_ids=["a1"])],
            )
        ]
    )
    temps: list[float] = []

    class _FlakyLLM:
        async def generate_structured(self, *, temperature: float, **_kw: Any) -> RecapPointsOutput:
            temps.append(temperature)
            if len(temps) == 1:
                raise LLMStructuredOutputError("boom")
            return good

    recap = await llm_digest._generate_point_sections(
        cast(Any, _FlakyLLM()),
        "PROMPT",
        max_tokens=4000,
        think=False,
        known_ids=KNOWN,
        point_sources={},
    )
    assert temps == [llm_digest.DIGEST_TEMPERATURE, llm_digest.DIGEST_TEMPERATURE + 0.2]
    assert len(recap.sections) == 1


@pytest.mark.asyncio
async def test_point_sections_keeps_first_output_if_rep_retry_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.digest import llm_digest
    from src.tools.llm_client import LLMStructuredOutputError

    monkeypatch.setattr(llm_digest, "digest_deep_dive_cap_guard_enabled", lambda: False)

    bad = RecapPointsOutput(
        sections=[
            RecapPointSection(
                heading="節",
                points=[RecapPoint(text="あ" * 100, article_ids=["a1"] * 4)],
            )
        ]
    )
    calls = 0

    class _FailRetryLLM:
        async def generate_structured(self, **_kw: Any) -> RecapPointsOutput:
            nonlocal calls
            calls += 1
            if calls == 1:
                return bad
            raise LLMStructuredOutputError("retry failed")

    recap = await llm_digest._generate_point_sections(
        cast(Any, _FailRetryLLM()),
        "PROMPT",
        max_tokens=4000,
        think=False,
        known_ids=KNOWN,
        point_sources={},
    )
    assert calls == 2
    assert len(recap.sections) == 1
    assert recap.sections[0].article_ids == ["a1"]
