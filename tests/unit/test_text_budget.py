"""上限を超えた文を「途中で切らず」に縮める (2026-11-20、11-19 監査 P0-2)。

週次の状況総括が 9 週続けて 6,000 字の途中で切れたまま投稿されていた。
上限を超えたら行の境界 → 文の境界で縮め、省いた分を明示する。
"""

from __future__ import annotations

from src.tools.text_budget import (
    OMITTED_NOTE,
    cut_at_sentence,
    trim_summary_for_step,
    trim_to_boundary,
)


def test_under_cap_is_unchanged() -> None:
    assert trim_to_boundary("短い文。", 100) == ("短い文。", 0)


def test_cuts_at_line_boundary_and_notes_omitted_lines() -> None:
    lines = [f"【拡大】判定{i} の動き。含意の文。" for i in range(40)]
    text = "\n".join(lines)
    out, omitted = trim_to_boundary(text, 300)
    assert len(out) <= 300
    assert omitted > 0
    assert out.endswith(OMITTED_NOTE.format(n=omitted))
    kept = out.rsplit("\n", 1)[0].split("\n")
    assert all(line in lines for line in kept)  # 行の途中で切っていない
    assert len(kept) + omitted == len(lines)


def test_single_long_line_cuts_at_sentence_end() -> None:
    text = "一文目です。" * 50 + "途中で終わる文"
    out, omitted = trim_to_boundary(text, 100)
    assert len(out) <= 100
    body = out.rsplit("\n", 1)[0]
    assert body.endswith("。")
    assert omitted >= 1


def test_no_sentence_boundary_falls_back_to_hard_cap() -> None:
    text = "あ" * 500
    out, _ = trim_to_boundary(text, 100)
    assert len(out) <= 100


def test_cut_at_sentence_keeps_versions_whole() -> None:
    """CT-09: cut_at_sentence は英語のピリオド (版番号) で切らず、日本語の文末で切る。"""
    s1 = "直ちにバージョン 7.8.9 へ更新すること。"
    s2 = "追加の回避策として 12.3.4 以降の修正版を適用してください。"
    text = s1 + s2
    # s1 + 途中 (12.3. の手前・途中) の位置で切っても s1 の文末で止まり版番号を割らない
    out = cut_at_sentence(text, len(s1) + 15)
    assert out == s1
    assert "12.3" not in out


def test_trim_ends_at_sentence(monkeypatch: object) -> None:
    """IS-05: 許可された step は文末境界で切り、対象外 step は字数で切る。"""
    import pytest

    mp = monkeypatch
    assert isinstance(mp, pytest.MonkeyPatch)
    mp.setenv("SUMMARY_TRIM_BOUNDARY", "llm_digest,pair")
    text = "第一文の要約です。" * 10 + "途中で途切れる長い末尾の文章"
    out_enabled = trim_summary_for_step("llm_digest", text, 60)
    assert len(out_enabled) <= 60
    assert out_enabled.rsplit("\n", 1)[0].endswith("。")

    out_disabled = trim_summary_for_step("event_kind", text, 60)
    assert out_disabled == text[:60]


# ---- WF-1-01a: 切断基本処理 + InputBudget / CallOutcome ----


def test_cut_at_paragraph_and_sentence_report() -> None:
    from src.tools.text_budget import cut_at_paragraph, cut_at_sentence_with_report

    text = "第一段落です。詳細あり。\n\n第二段落です。ここは長い本文が続きます。"
    out, trunc = cut_at_paragraph(text, 20)
    assert trunc is True
    assert out == "第一段落です。詳細あり。"

    unchanged, trunc2 = cut_at_paragraph(text, 200)
    assert unchanged == text
    assert trunc2 is False

    s_out, s_trunc = cut_at_sentence_with_report("一文目。二文目の途中が長い。", 8)
    assert s_trunc is True
    assert s_out == "一文目。"


def test_excerpt_head_plus_windows_preserves_head_and_captures_tail_needles() -> None:
    from src.tools.text_budget import excerpt_head_plus_windows

    head = "A" * 1800
    middle = "B" * 800
    needle_area = " 被害件数は 12,345 件と確認された。"
    tail = middle + needle_area + ("C" * 1000) + " CVE-2026-9999 が悪用された。"
    full = head + tail

    excerpt, matched, dropped = excerpt_head_plus_windows(
        full,
        1800,
        ["12,345", "CVE-2026-9999"],
        max_windows=3,
        window_radius=80,
        max_total_chars=3600,
    )
    assert excerpt.startswith(head)
    assert "12,345" in excerpt
    assert "CVE-2026-9999" in excerpt
    assert set(matched) == {"12,345", "CVE-2026-9999"}
    assert dropped == []


def test_excerpt_head_plus_windows_reports_dropped_when_cap_exceeded() -> None:
    from src.tools.text_budget import excerpt_head_plus_windows

    head = "H" * 100
    tail = ("x" * 200) + "NEEDLE1" + ("y" * 200) + "NEEDLE2" + ("z" * 200)
    excerpt, matched, dropped = excerpt_head_plus_windows(
        head + tail, 100, ["NEEDLE1", "NEEDLE2"], max_windows=1, window_radius=20
    )
    assert excerpt.startswith(head)
    assert matched == ["NEEDLE1"]
    assert dropped == ["NEEDLE2"]


def test_extract_priority_paragraphs_filters_unrelated_and_boilerplate() -> None:
    from src.tools.text_budget import extract_priority_paragraphs

    p1 = "AcmeCorp でランサムウェア侵害が発生し、CVE-2026-1111 が悪用された。"
    p2 = "調査チームが初期侵入経路と横展開を分析している。"
    p_noise = "別の企業 FooBarInc の四半期決算は過去最高益 500 億円を記録した。" * 3
    p_rel = "AcmeCorp は顧客 45,000 名の個人情報が流出したと発表した。"
    p_boiler = "関連記事\nAcmeCorp の過去のプレスリリース一覧はこちら 99 件。"
    full = "\n\n".join([p1, p2, p_noise, p_rel, p_boiler])

    out, trunc, used_marker = extract_priority_paragraphs(
        full, 220, title="AcmeCorp ランサムウェア侵害"
    )
    assert trunc is True
    assert used_marker is True
    assert "AcmeCorp" in out
    assert "45,000" in out
    assert "FooBarInc" not in out
    assert "関連記事" not in out
    assert len(out) <= 220


def test_input_budget_and_call_outcome_dataclasses() -> None:
    from src.tools.text_budget import CallOutcome, InputBudget

    b = InputBudget(
        step="event_news",
        total_items=10,
        included_items=8,
        omitted_items=2,
        original_chars=5000,
        emitted_chars=3200,
        truncated_items=1,
    )
    o = CallOutcome(
        call_id="uuid-1",
        step="event_news",
        prompt_sha="abc",
        prompt_ref="inline:test",
        hit_output_cap=True,
        salvage_used=False,
    )
    assert b.omitted_items == 2
    assert o.step == "event_news"
    assert o.hit_output_cap is True
