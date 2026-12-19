"""src.tools.text_sanitizer のテスト (Phase 5L-2)。"""

from __future__ import annotations

from src.tools.text_sanitizer import (
    cut_json_tail,
    cut_repetition_tail,
    dominant_script,
    has_html_residue,
    has_json_tail,
    sanitize_for_display,
    title_similarity,
)


class TestSanitizeForDisplay:
    def test_strips_html_tags(self) -> None:
        assert sanitize_for_display("Conti が逮捕</td>") == "Conti が逮捕"

    def test_strips_complex_html_tags(self) -> None:
        result = sanitize_for_display('<a href="x">link</a> text')
        assert result == "link text"

    def test_decodes_html_entities(self) -> None:
        assert sanitize_for_display("AT&amp;T が侵害") == "AT&T が侵害"
        assert sanitize_for_display("&lt;script&gt;") == "<script>"

    def test_normalizes_unicode_nfkc(self) -> None:
        # 全角英数 → 半角英数
        assert sanitize_for_display("ＡＰＴ４１") == "APT41"

    def test_strips_control_characters(self) -> None:
        assert sanitize_for_display("hello\x00world") == "helloworld"
        assert sanitize_for_display("\x01\x02fragment\x07") == "fragment"

    def test_collapse_whitespace_optional(self) -> None:
        assert sanitize_for_display("  a   b  ", collapse_whitespace=True) == "a b"
        # collapse=False ならそのまま
        assert sanitize_for_display("  a   b  ", collapse_whitespace=False) == "  a   b  "

    def test_max_length_truncation(self) -> None:
        text = "x" * 200
        result = sanitize_for_display(text, max_length=100)
        assert len(result) == 100

    def test_none_returns_empty(self) -> None:
        assert sanitize_for_display(None) == ""
        assert sanitize_for_display("") == ""

    def test_preserves_japanese_text(self) -> None:
        text = "日本企業へのサプライチェーン攻撃"
        assert sanitize_for_display(text) == text

    def test_realistic_feed_title_with_td_residue(self) -> None:
        """RSS feed で観測された </td> 末尾混入の典型例。"""
        text = "Conti および Akira の提携者が 8 年の禁錮刑</td>"
        assert sanitize_for_display(text) == "Conti および Akira の提携者が 8 年の禁錮刑"


class TestHasHtmlResidue:
    def test_detects_html_tags(self) -> None:
        assert has_html_residue("foo<a>bar</a>") is True
        assert has_html_residue("text</td>") is True

    def test_detects_html_entities(self) -> None:
        assert has_html_residue("AT&amp;T") is True
        assert has_html_residue("&#39;quote&#39;") is True

    def test_clean_text_returns_false(self) -> None:
        assert has_html_residue("plain text") is False
        assert has_html_residue("日本企業の発表") is False

    def test_none_or_empty_returns_false(self) -> None:
        assert has_html_residue(None) is False
        assert has_html_residue("") is False


class TestJsonTailCut:
    """LLM が JSON 文字列を閉じ損ねると後続フィールドが値へ流れ込む (2026-08-18)。

    本番 33 件で発生し、300 字 truncate のせいで「少し長い対処」に見えて 2 か月
    検知できなかった。**先頭の正しい 1 文は救い、署名以降だけ捨てる**。
    """

    def test_cuts_the_leaked_json_continuation(self) -> None:
        text = (
            '最新バージョンへ更新すること。 ",\n'
            '  "article_type": "press",\n'
            '  "routing_flags": {\n    "japan_targeted": false,'
        )

        assert cut_json_tail(text) == "最新バージョンへ更新すること。"

    def test_cuts_when_separator_is_inline(self) -> None:
        """区切りが改行を挟まない形もある (実データより)。"""
        text = 'カスタムドメインへ移行を検討すべきである。\\n\\n\',"analyst_note": "注意が必要。"'

        assert cut_json_tail(text) == "カスタムドメインへ移行を検討すべきである。"

    def test_keeps_prose_with_quotes_and_colons(self) -> None:
        """日本語の散文は切らない — 引用符もコロンも普通に出る。"""
        text = 'OpenSSL を更新し、"Trusted Clients" 等で範囲を制限。注意: 再起動が必要。'

        assert cut_json_tail(text) == text
        assert has_json_tail(text) is False

    def test_detects_residue_for_audit(self) -> None:
        assert has_json_tail('対処。 ", "article_type": "breaking"') is True
        assert has_json_tail("") is False
        assert has_json_tail(None) is False

    def test_empty_input_is_empty_string(self) -> None:
        assert cut_json_tail(None) == ""


class TestTitleSimilarity:
    """抽出本文が当該記事のものかを測る指標 (2026-08-18)。

    取得は 200 でも別記事の本文が入ることがあり、「取得成功 N 件」しか見ていなかった
    ため 2 か月検知できなかった。fetch の成否とは別の軸として測る。
    """

    def test_identical_titles_score_one(self) -> None:
        t = "Worm Targets More Than 2,000 npm Package Versions"

        assert title_similarity(t, t) == 1.0

    def test_site_name_suffix_does_not_lower_the_score(self) -> None:
        """短い側を分母にする理由 — サイト名の付加で不当に下げない。"""
        assert (
            title_similarity(
                "Zoom Flaws Facilitate Zero-Click RCE",
                "Zoom Flaws Facilitate Zero-Click RCE | DataBreachToday",
            )
            == 1.0
        )

    def test_different_articles_score_zero(self) -> None:
        assert (
            title_similarity(
                "Worm Targets More Than 2,000 npm Package Versions",
                "Open Secure AI Alliance Proposes AI Agent Security Rules",
            )
            == 0.0
        )

    def test_japanese_titles_are_measurable(self) -> None:
        """⚠ 空白区切りの語トークンでは日本語 1 文が 1 トークンになり測れない。"""
        score = title_similarity(
            "不正アクセスによる情報漏えいの可能性",
            "不正アクセスによる情報漏えいの可能性について",
        )

        assert score == 1.0

    def test_empty_input_scores_zero_not_one(self) -> None:
        """判定材料が無いのを「一致」と誤らせない (呼び出し側が None 扱いにする)。"""
        assert title_similarity("", "something") == 0.0
        assert title_similarity(None, None) == 0.0


class TestDominantScript:
    """文字種の主要判定 (2026-08-19)。

    同一性比較は文字 n-gram のため、文字種が違うタイトル対は常に 0 点になり
    「別記事混入」と区別できない。初日実測で警告の大半 (抜き取り 4 件中 3 件) が
    この型の誤検知だった — 検出器側で「判定材料なし」に倒すための部品。
    """

    def test_classifies_each_major_script(self) -> None:
        assert dominant_script("Critical RCE in Apache") == "latin"
        assert dominant_script("マイクロソフトが月例更新を公開") == "cjk"
        assert dominant_script("보안 업데이트 권고") == "hangul"
        assert dominant_script("Обновление безопасности") == "cyrillic"

    def test_mixed_title_returns_the_majority_script(self) -> None:
        # 日本語記事タイトルに英製品名が混ざる形が最頻 — cjk が勝つこと
        assert dominant_script("Apache HTTP/2 の重大な脆弱性、悪用が進行中") == "cjk"

    def test_symbols_only_or_empty_is_none(self) -> None:
        assert dominant_script("2026-08-19 #1") is None
        assert dominant_script("") is None
        assert dominant_script(None) is None


class TestCutRepetitionTail:
    """LLM の反復暴走ループ切断 (2026-12-19)。"""

    def test_cuts_numbered_ip_loop_including_digit_jitter(self) -> None:
        body = (
            "Zscaler は中国語話者による攻撃活動を特定した。"
            "Zscaler は IoC として、以下の 4 件を公表している。"
            "1. 192.168.1.1 (C2 ドメイン/IP) "
            "2. 192.168.1.2 (C2 ドメイン/IP) "
            "3. 192.168.1.3 (C2 ド2メイン/IP) "
            "4. 192.168.1.4 (C2 ドメイン/IP) "
            "5. 192.168.1.5 (C2 ドメイン/IP) "
            "6. 192.168.1.6 (C2 ドメイン/IP)"
        )
        out = cut_repetition_tail(body)
        assert "192.168.1.5" not in out
        assert "Zscaler は中国語話者による攻撃活動を特定した。" in out

    def test_cuts_consecutive_repeated_phrase_loop(self) -> None:
        repeated = "パスポート番号の有効機関の国籍・パスポート番号の有効機関の有効期限・"
        head = "攻撃者は以下の情報を窃取したと主張している。"
        body = head + repeated * 6
        out = cut_repetition_tail(body)
        # 本文が短い場合は 1 回目を残し、2 回目以降の暴走だけ切る
        assert out == head + repeated
        assert len(out) < len(body)

    def test_leaves_normal_numbered_steps_untouched(self) -> None:
        body = (
            "推奨される緩和策は以下の通り。"
            "1. 暗号利用箇所の棚卸しを実施する "
            "2. TLS 1.3 へ段階的に移行する "
            "3. 認証トークンを即時ローテーションする "
            "4. 外部公開エンドポイントを監査する "
            "5. 監視ルールを更新して異常通信を検知する"
        )
        assert cut_repetition_tail(body) == body

    def test_empty_and_none(self) -> None:
        assert cut_repetition_tail(None) == ""
        assert cut_repetition_tail("") == ""
