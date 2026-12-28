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
