"""末尾定型フッター除去 (src/tools/boilerplate_trim.py) の単体テスト。"""

from __future__ import annotations

from src.tools.boilerplate_trim import strip_trailing_boilerplate


def test_strips_trailing_social_cta_and_image_credit() -> None:
    src = (
        "攻撃者は脆弱性を悪用した。\n\n"
        "Follow us on Google News, LinkedIn, and X to Get Instant Updates and "
        "Set GBH as a Preferred Source in Google.\n\n"
        "圖片來源:"
    )
    cleaned, removed = strip_trailing_boilerplate(src)
    assert removed == 2
    assert cleaned == "攻撃者は脆弱性を悪用した。"


def test_preserves_body_prose_and_mid_article_lines() -> None:
    src = (
        "Follow us on Google News, LinkedIn, and X to Get Instant Updates.\n\n"
        "本文の段落は削除しない。"
    )
    cleaned, removed = strip_trailing_boilerplate(src)
    assert removed == 0
    assert cleaned == src


def test_preserves_related_headings() -> None:
    src = "本文。\n\nRelated: Some headline"
    cleaned, removed = strip_trailing_boilerplate(src)
    assert removed == 0
    assert cleaned == src
