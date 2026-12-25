"""事象ニュースの台湾の語の置き換え (2026-11-28 確定)。"""

from __future__ import annotations

from src.eventnews.models import EventNewsDraft, FactItem
from src.eventnews.zh_terms import apply_zh_terms, replace_zh_terms


def _draft() -> EventNewsDraft:
    return EventNewsDraft(
        headline="蜜罐が観測した攻撃",
        bluf="網銀の不正送金で無障礙権限が悪用された。",
        key_points=["偽冒短劇Appで配布された"],
        facts=[FactItem(text="対象は網銀の利用者 [1]")],
    )


def test_replace_known_terms_longest_first() -> None:
    out, counts = replace_zh_terms("偽冒短劇Appが網銀を狙う")
    assert out == "偽のショートドラマAppがネットバンキングを狙う"
    assert counts == {"偽冒短劇": 1, "網銀": 1}


def test_japanese_text_is_untouched() -> None:
    text = "ハニーポットが観測した攻撃。偽装されたアプリ。"
    assert replace_zh_terms(text) == (text, {})


def test_rewrites_all_fields() -> None:
    out, _ = apply_zh_terms(_draft())
    assert out.headline == "ハニーポットが観測した攻撃"
    assert out.bluf == "ネットバンキングの不正送金でアクセシビリティ権限が悪用された。"
    assert out.key_points == ["偽のショートドラマAppで配布された"]
    assert out.facts[0].text == "対象はネットバンキングの利用者 [1]"
