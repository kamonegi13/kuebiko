# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""事象ニュースの下書きの決定論の直し (EVENTNEWS_DRAFT_FIXES、2026-11-27)。"""

from __future__ import annotations

import pytest

from src.eventnews import draft_fixes as df
from src.eventnews.models import EventNewsDraft, FactItem


def test_single_source_clause_removed_keeps_hedge() -> None:
    t, c = df.fix_text(
        "攻撃者は 2 校目の大学にも侵入したとされるが、この点は 1 媒体のみが報じている。"
    )
    assert t == "攻撃者は 2 校目の大学にも侵入したとされる。"
    assert c == {"single_source": 1}


def test_single_source_report_form() -> None:
    t, _ = df.fix_text("国防総省も含まれると報じられているが、これは 1 媒体のみの報道である。")
    assert t == "国防総省も含まれると報じられている。"


def test_standalone_single_source_sentence_removed() -> None:
    t, c = df.fix_text("ドメインは停止された。これは 1 媒体のみの報道である。")
    assert t == "ドメインは停止された。" and c["single_source"] == 1


def test_dst_fixed_only_in_winter_months() -> None:
    t, c = df.fix_text("同社は 11 月 20 日中央欧州夏時間の午前 8 時 55 分に発表した。")
    assert "中央欧州時間" in t and c == {"dst": 1}
    t2, c2 = df.fix_text("7 月 3 日の米東部夏時間に公開された。")
    assert "米東部夏時間" in t2 and c2 == {}


def test_untouched_text_has_no_counts() -> None:
    assert df.fix_text("複数の媒体が報じている。") == ("複数の媒体が報じている。", {})


def _draft() -> EventNewsDraft:
    return EventNewsDraft(
        headline="見出し",
        bluf="要約",
        key_points=["要点"],
        facts=[
            FactItem(text="停止されたとされるが、この点は 1 媒体のみが報じている。", source_index=1)
        ],
    )


def test_apply_respects_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(df.MODE_ENV, "shadow")
    d, counts = df.apply_draft_fixes(_draft())
    assert counts == {"single_source": 1} and d.facts[0].text.endswith("報じている。")
    monkeypatch.setenv(df.MODE_ENV, "1")
    d, _ = df.apply_draft_fixes(_draft())
    assert d.facts[0].text == "停止されたとされる。" and d.facts[0].source_index == 1
    monkeypatch.delenv(df.MODE_ENV)
    assert df.apply_draft_fixes(_draft())[1] == {}
