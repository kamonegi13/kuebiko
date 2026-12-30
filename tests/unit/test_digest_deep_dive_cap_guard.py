"""WF-2-08a: DIGEST_DEEP_DIVE_CAP_GUARD unit tests."""

from __future__ import annotations

from typing import Any

import pytest

from src.digest.llm_digest import _generate_point_sections
from src.digest.recap_points import (
    CAP_GUARD_PROMPT_NOTE,
    GUARDED_POINT_ARTICLES_MAX,
    GUARDED_POINT_TEXT_MAX_CHARS,
    GUARDED_POINTS_MAX,
    GuardedRecapPoint,
    GuardedRecapPointSection,
    GuardedRecapPointsOutput,
    RecapPoint,
    RecapPointSection,
    RecapPointsOutput,
    to_recap_points,
)


def test_guarded_schema_enforces_bounds_and_dedups_article_ids() -> None:
    schema = GuardedRecapPointsOutput.model_json_schema()
    defs = schema.get("$defs", {})
    pt = defs["GuardedRecapPoint"]["properties"]
    assert pt["text"]["maxLength"] == GUARDED_POINT_TEXT_MAX_CHARS
    assert pt["article_ids"]["maxItems"] == GUARDED_POINT_ARTICLES_MAX
    sec = defs["GuardedRecapPointSection"]["properties"]
    assert sec["points"]["maxItems"] == GUARDED_POINTS_MAX

    guarded = GuardedRecapPointsOutput(
        sections=[
            GuardedRecapPointSection(
                heading="見出し",
                points=[
                    GuardedRecapPoint(text="要約文。", article_ids=["a1", "a1", "a2", ""]),
                ],
            )
        ]
    )
    plain = to_recap_points(guarded)
    assert plain.sections[0].points[0].article_ids == ["a1", "a2"]


@pytest.mark.asyncio
async def test_generate_point_sections_switches_schema_and_note_by_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[type[Any], str]] = []

    class _SpyLLM:
        async def generate_structured(self, *, prompt: str, schema: type[Any], **_kw: Any) -> Any:
            seen.append((schema, prompt))
            if schema is GuardedRecapPointsOutput:
                return GuardedRecapPointsOutput(
                    sections=[
                        GuardedRecapPointSection(
                            heading="主題",
                            points=[GuardedRecapPoint(text="要点。", article_ids=["a1"])],
                        )
                    ]
                )
            return RecapPointsOutput(
                sections=[
                    RecapPointSection(
                        heading="主題",
                        points=[RecapPoint(text="要点。", article_ids=["a1"])],
                    )
                ]
            )

    monkeypatch.setenv("DIGEST_DEEP_DIVE_CAP_GUARD", "0")
    await _generate_point_sections(
        _SpyLLM(),  # type: ignore[arg-type]
        "base prompt",
        max_tokens=4000,
        think=False,
        known_ids=frozenset({"a1"}),
        point_sources={},
    )
    assert seen[-1][0] is RecapPointsOutput
    assert seen[-1][1] == "base prompt"

    monkeypatch.setenv("DIGEST_DEEP_DIVE_CAP_GUARD", "1")
    await _generate_point_sections(
        _SpyLLM(),  # type: ignore[arg-type]
        "base prompt",
        max_tokens=4000,
        think=False,
        known_ids=frozenset({"a1"}),
        point_sources={},
    )
    assert seen[-1][0] is GuardedRecapPointsOutput
    assert CAP_GUARD_PROMPT_NOTE in seen[-1][1]
