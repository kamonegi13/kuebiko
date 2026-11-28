"""群化の対の問い v3 の文面・並び・欄の行・形式 (2026-11-28)。"""

from __future__ import annotations

from typing import Any

import pytest

from src.eventnews import pair_probe, pair_probe_v3
from src.eventnews.article_scope import ArticleScope
from src.eventnews.pair_probe_v3 import (
    DEFINITION_V3,
    ArticleFields,
    ArticleText,
    definition_question_v3,
)
from src.tools.probe_format import PROBE_FORMAT_GEMMA4

NEW = ArticleText("新しい見出し", "新しい要約。")
OLD = ArticleText("古い見出し", "古い要約。")


def test_new_article_comes_first_and_definition_is_the_shared_prefix() -> None:
    q1 = definition_question_v3(NEW, OLD)
    q2 = definition_question_v3(NEW, ArticleText("別の見出し", "別の要約。"))
    assert q1.startswith(DEFINITION_V3)
    head = f"{DEFINITION_V3}\n\n記事A (新しい記事): 見出し: 新しい見出し\n要約: 新しい要約。"
    assert q1.startswith(head) and q2.startswith(head)
    assert q1.index("記事A") < q1.index("記事B")


def test_definition_orders_decisive_cues_and_carries_1128_decisions() -> None:
    order = [DEFINITION_V3.index(f"({i})") for i in range(1, 5)]
    assert order == sorted(order)
    assert "包含" in DEFINITION_V3.split("(2)")[0]  # 範囲が最初
    assert "提供者・委託先の侵害" in DEFINITION_V3  # 11-28 §1.1
    assert "KEV への追加" in DEFINITION_V3.split("(3)")[1]  # U1 は系統
    assert "当局の 1 本の発表に含まれる複数の措置も同一" in DEFINITION_V3  # U2
    assert "題が 1 件の事案でも中身が別々の事案を並べるなら" in DEFINITION_V3  # U3


def test_v3_differs_from_v2_and_has_its_own_version() -> None:
    assert pair_probe_v3.QUESTION_VERSION_V3 != pair_probe.QUESTION_VERSION
    assert pair_probe_v3.QUESTION_VERSION_V3 != pair_probe_v3.QUESTION_VERSION_V3_FIELDS
    assert DEFINITION_V3 != pair_probe.DEFINITION


def test_field_lines_only_when_requested_and_present() -> None:
    f = ArticleFields(
        scope=ArticleScope.MULTI,
        act="悪用",
        source="当局の勧告",
        date="発生 2026-11-20 (公表日)",
        identifiers=("CVE-2026-0001", "CVE-2026-0001", "CVE-2026-0002"),
    )
    a = ArticleText("見出し", "要約。", f)
    plain = definition_question_v3(a, OLD)
    assert "\n範囲:" not in plain and "識別子:" not in plain
    with_f = definition_question_v3(a, OLD, with_fields=True)
    assert "範囲: 別々の事案を並べる" in with_f
    assert "行為: 悪用\n発表元: 当局の勧告\n日付: 発生 2026-11-20 (公表日)" in with_f
    assert "識別子: CVE-2026-0001, CVE-2026-0002" in with_f


def test_unknown_scope_and_empty_fields_emit_no_lines() -> None:
    a = ArticleText("見出し", "要約。", ArticleFields(scope=ArticleScope.UNKNOWN))
    q = definition_question_v3(a, OLD, with_fields=True)
    assert q == definition_question_v3(ArticleText("見出し", "要約。"), OLD, with_fields=True)


def test_identifiers_are_capped() -> None:
    ids = tuple(f"CVE-2026-{i:04d}" for i in range(10))
    a = ArticleText("見出し", "要約。", ArticleFields(identifiers=ids))
    line = [
        x
        for x in definition_question_v3(a, OLD, with_fields=True).split("\n")
        if x.startswith("識別子")
    ][0]
    assert line.count("CVE-") == pair_probe_v3.MAX_IDENTIFIERS


async def test_probe_pair_v3_reads_gemma4_format(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def fake(
        step: Any, question: str, choices: tuple[str, ...], **kw: Any
    ) -> dict[str, float]:
        seen.update(kw, question=question, choices=choices)
        return {"同一": 0.9, "系統": 0.05, "包含": 0.03, "別": 0.02}

    monkeypatch.setattr(pair_probe_v3, "probe_choice", fake)
    got = await pair_probe_v3.probe_pair_v3(NEW, OLD, config=object())  # type: ignore[arg-type]
    assert got is not None and got["同一"] == 0.9
    assert seen["probe_format"] == PROBE_FORMAT_GEMMA4
    assert seen["choices"] == ("同一", "系統", "包含", "別")
    assert seen["question"] == definition_question_v3(NEW, OLD)
