"""CNRU-TRANSLATE-BLIND の言語判定 (scripts/replay/cnru_lang.py)。"""

# ruff: noqa: E501
from scripts.replay.cnru_lang import (
    LANG_RU,
    LANG_ZH_HANS,
    SIMPLIFIED_ONLY,
    TRADITIONAL_ONLY,
    char_lists_sha256,
    detect_language,
)


def test_russian_text_is_ru() -> None:
    assert detect_language("Министерство обороны сообщило о кибератаке 2026 года.") == LANG_RU


def test_simplified_chinese_is_zh_hans() -> None:
    assert (
        detect_language("国家网络安全中心发布报告，称这个组织对多个关键设施进行了攻击。")
        == LANG_ZH_HANS
    )


def test_traditional_chinese_is_excluded() -> None:
    assert detect_language("國家網路安全中心發布報告，稱這個組織對多個關鍵設施進行了攻擊。") == ""


def test_japanese_with_kana_is_excluded() -> None:
    assert detect_language("国家のネットワークに対する攻撃が報告された。") == ""


def test_english_and_empty_are_excluded() -> None:
    assert detect_language("The ministry reported a cyberattack.") == ""
    assert detect_language("") == ""
    assert detect_language("12345 !!!") == ""


def test_char_lists_are_disjoint_and_hash_is_stable() -> None:
    assert not (SIMPLIFIED_ONLY & TRADITIONAL_ONLY)
    assert len(char_lists_sha256()) == 64
