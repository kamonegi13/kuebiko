"""EVENT_KIND_SYSTEM_V2: s26r・s27 の教師 (``[task: kind]``) と同じ system 文面の旗。"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from src.eventnews.event_kind import SYSTEM, SYSTEM_V2, KindVerdict, classify, system_prompt

#: dataset_s26* / dataset_s27_rb8_det18 の ``[task: kind]`` の system (印を除く)
_TEACHER_KIND_SYSTEM = (
    "あなたは日本の CTI アナリストです。記事を 1 つの種別に分類します。\n"
    "- advisory: ベンダ/当局の勧告・修正の告知 "
    "(1 社の 1 回の告知に CVE が複数載るもの、1 社の製品だけの KEV 追加を含む)\n"
    "- exploitation: 特定の脆弱性が悪用されている・攻撃が進行しているという報告\n"
    "- breach: 特定組織の被害・侵害・流出の公表や掲載\n"
    "- stats: 露出台数・集計・調査統計の報告\n"
    "- roundup: 別々の事案・別々の製品やベンダーを並べた記事 "
    "(週報・日報・ダイジェスト・ニュースレター、複数ベンダーの KEV 追加、月例の更新の一覧)\n"
    "- 1 社の 1 回の告知・リリースに CVE が数件載るだけの記事、1 つの事案に複数の脆弱性が絡む記事、"
    "同じ事案の続報は roundup にしない "
    "(1 社の月例の更新でも別々の製品の修正を多数並べたものは roundup)\n"
    "- other: 上のどれでもない"
)


def test_system_v2_matches_teacher_bytes() -> None:
    assert SYSTEM_V2 == _TEACHER_KIND_SYSTEM


def test_system_prompt_flag_selects_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EVENT_KIND_SYSTEM_V2", raising=False)
    assert system_prompt() == SYSTEM
    monkeypatch.setenv("EVENT_KIND_SYSTEM_V2", "0")
    assert system_prompt() == SYSTEM
    monkeypatch.setenv("EVENT_KIND_SYSTEM_V2", "1")
    assert system_prompt() == SYSTEM_V2


@pytest.mark.asyncio
async def test_classify_passes_selected_system(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = AsyncMock()
    llm.generate_structured.return_value = KindVerdict(kind="breach")
    monkeypatch.delenv("EVENT_KIND_SYSTEM_V2", raising=False)
    assert await classify(llm, "t", "s") == "breach"
    assert llm.generate_structured.await_args.kwargs["system"] == SYSTEM
    monkeypatch.setenv("EVENT_KIND_SYSTEM_V2", "1")
    await classify(llm, "t", "s")
    assert llm.generate_structured.await_args.kwargs["system"] == SYSTEM_V2
