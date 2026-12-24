"""日本語出力への他言語文字混入・創作 Markdown 強調の検出テスト。"""

from __future__ import annotations

from src.tools.script_leak import (
    find_cjk_residue,
    find_hangul_leaks,
    has_invented_markdown_bold,
)


def test_hangul_leak_detection() -> None:
    assert find_hangul_leaks("課徴金 128억 3,600만ウォンと 166만명") == ("억", "만", "만명")
    assert find_hangul_leaks("日本語の本文のみ") == ()
    assert find_hangul_leaks("原文そのまま의 語", source="原文そのまま의 語") == ()


def test_cjk_residue_ignores_quoted_titles_and_flags_prose() -> None:
    assert find_cjk_residue("《中华人民共和国网络安全法》に基づき公表する。") == ()
    assert find_cjk_residue("根据《中华人民共和国网络安全法》に基づき公表する。") == ("根据",)
    assert find_cjk_residue("開源の CMS である WordPress を修正した。") == ("開源",)
    assert find_cjk_residue("圖片來源: Example") == ("圖片來源",)
    assert find_cjk_residue("通常の日本語解説文。") == ()


def test_invented_markdown_bold() -> None:
    assert has_invented_markdown_bold("**主なポイント:**", "Key points:")
    assert not has_invented_markdown_bold("**主なポイント:**", "**Key points:**")
    assert not has_invented_markdown_bold("主なポイント:", "Key points:")
