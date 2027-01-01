"""翻訳のタグ行常時保持 (is_tag_line / passthrough / echo 免除) 単体テスト (Commit 3a)。"""

from __future__ import annotations

import pytest

from src.cti.body_translator import find_echo_match
from src.cti.translate_passthrough import is_tag_line, protect_chunk, restore_chunk


class TestTagLineAlwaysOn:
    """70/70 (100%) で確定した tag_line 常時保持の肯定・厳格否定テスト (S6)。"""

    @pytest.mark.parametrize(
        "line",
        [
            "malware, ransomware, phishing, threat intel",
            "apt, zero-day, vulnerability, enterprise security, patch management",
            "cloud security, endpoint detection, incident response, forensics",
        ],
    )
    def test_valid_tag_lines_accepted(self, line: str) -> None:
        assert is_tag_line(line) is True

    @pytest.mark.parametrize(
        "line,reason",
        [
            # 30文字超・4要素以上・小文字開始だが ':' を含む
            ("tags: malware, ransomware, phishing, threat intel", "colon_present"),
            # 30文字超・4要素以上・小文字開始だが文末ピリオドあり
            ("malware, ransomware, phishing, threat intel.", "sentence_end_punct"),
            # 30文字超・4要素以上・小文字開始だが stopword ('is') あり
            ("malware is active, ransomware, phishing, threat intel", "stopword_is"),
            # 30文字超・4要素以上・小文字開始だが日本語混在 (>5% non-latin)
            ("malware, ransomware, phishing, サイバー攻撃", "non_latin_ratio"),
            # 30文字超・4要素以上だが先頭大文字 (通常の英文見出し・散文)
            ("Malware, Ransomware, Phishing, Threat Intel", "leading_upper"),
        ],
    )
    def test_s6_single_condition_violation_rejected(self, line: str, reason: str) -> None:
        assert len(line) >= 30, f"test fixture must exceed min_chars ({reason})"
        assert len(line.split(",")) >= 4, f"test fixture must have >=4 elements ({reason})"
        assert is_tag_line(line) is False, f"expected False for {reason}"

    def test_code_line_is_no_longer_retained(self) -> None:
        """コード行の拡張保持は YAGNI で撤去済: 記号を含むコード風散文は保持しない。"""
        assert is_tag_line("===OUTER_PRIVESC_DONE===") is False
        assert is_tag_line("attackers stole $5 million in cbBTC tokens") is False

    def test_passthrough_and_echo_exempt_tag_line_unconditionally(self) -> None:
        tag = "malware, ransomware, phishing, threat intel, enterprise security"
        source = f"Attackers exploited a flaw in edge appliances.\n{tag}"
        protected = protect_chunk(source)
        assert protected.has_tokens
        assert "⟦K1⟧" in protected.text
        restored = restore_chunk(protected, "攻撃者がエッジ機器の脆弱性を悪用した。\n⟦K1⟧")
        assert restored.text.endswith(tag)
        # 翻訳後にタグ行がそのまま残っていても echo 誤検知しない
        assert find_echo_match(source, restored.text) is None
