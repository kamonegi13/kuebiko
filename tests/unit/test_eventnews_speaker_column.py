"""IN-17 (EVENTNEWS_SPEAKER_COLUMN) の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.eventnews import anchored_generator, generator, speaker_check, v8_rows
from src.eventnews.models import MemberArticle


def _sample_members() -> list[MemberArticle]:
    return [
        MemberArticle(
            article_id="a1",
            title="Vendor confirms breach after security researcher warning",
            url="https://example.test/news/1",
            feed_title="Security News",
            feed_url="https://example.test/feed",
            host="example.test",
            importance="high",
            category="incident",
            status="posted",
            anchor_ts=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
            summary="Acme Corp confirmed a breach. Researcher Jane Doe advised rotating keys.",
            body=(
                "Acme Corp confirmed unauthorized access to customer data on Dec 19. "
                "Independent researcher Jane Doe warned organizations to rotate API keys."
            ),
            entities=frozenset({("victim_org", "acme corp")}),
        )
    ]


def _make_row(
    *,
    text: str = "Acme Corp が不正アクセスを確認した。",
    speaker: str = "Acme Corp",
    source_index: int = 1,
) -> v8_rows.FactRowV8Speaker:
    return v8_rows.FactRowV8Speaker(
        text=text,
        source_index=source_index,
        paragraph=1,
        section="what",
        anchor="Acme Corp confirmed unauthorized access to customer data",
        subject="Acme Corp",
        date="2026-12-19",
        date_role="event",
        speaker=speaker,
    )


def test_prompt_and_schema_unchanged_when_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_SPEAKER_COLUMN", "0")
    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "1")
    monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", "1")

    members = _sample_members()
    prompt_default = generator.build_prompt(members, "(なし)")
    prompt_explicit_off = generator.build_prompt(members, "(なし)", speaker_column=False)
    assert prompt_default == prompt_explicit_off
    assert '"speaker":' not in prompt_default
    assert "- **speaker**:" not in prompt_default

    schema_cls = anchored_generator.v9_slim_schema()
    assert schema_cls is v8_rows.EventNewsDraftV9Slim
    schema = schema_cls.model_json_schema()
    fact_props = schema["$defs"]["FactRowV8"]["properties"]
    assert "speaker" not in fact_props


def test_flag_on_includes_speaker_in_prompt_and_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_SPEAKER_COLUMN", "1")
    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "1")
    monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", "1")

    prompt_on = generator.build_prompt(_sample_members(), "(なし)")
    assert '"speaker":' in prompt_on
    assert "- **speaker**:" in prompt_on

    schema_cls = anchored_generator.v9_slim_schema()
    assert schema_cls is v8_rows.EventNewsDraftV9SlimSpeaker
    schema = schema_cls.model_json_schema()
    fact_props = schema["$defs"]["FactRowV8Speaker"]["properties"]
    assert "speaker" in fact_props


def test_unknown_speaker_is_blanked() -> None:
    sources = {1: "Acme Corp confirmed unauthorized access. Jane Doe advised rotating keys."}
    rows = [
        _make_row(speaker="Acme Corp"),
        _make_row(speaker="Nonexistent Agency"),
        _make_row(speaker="記事"),
        _make_row(speaker="[記事]"),
        _make_row(speaker=""),
    ]
    res = speaker_check.validate_speaker_rows(rows, sources, log_shadow=False)
    assert res.blanked_count == 1
    assert [r.speaker for r in res.rows] == ["Acme Corp", "", "記事", "記事", ""]


def test_row_is_never_dropped() -> None:
    sources = {1: "Only Acme Corp appears in this article."}
    rows = [
        _make_row(speaker="Hallucinated Org A"),
        _make_row(speaker="Hallucinated Org B"),
        _make_row(speaker="記事", text="Acme Corp は API キーの更新を推奨したと述べた。"),
    ]
    res = speaker_check.validate_speaker_rows(rows, sources, log_shadow=False)
    assert len(res.rows) == len(rows)
    assert res.blanked_count == 2
    assert res.mismatch_count == 1
    assert [r.speaker for r in res.rows] == ["", "", "記事"]
