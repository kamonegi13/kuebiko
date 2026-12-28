"""M13 / AN-13 chat_answer 検査器のテスト。"""

from __future__ import annotations

from src.content_gates.chat_answer import unsupported_in_answer


def test_unsupported_cve_and_number_hit_with_suffix_note() -> None:
    """ツール結果にも質問にも無い CVE や数値があれば末尾注記つきの当たりを返す。"""
    hits = unsupported_in_answer(
        "CVE-2026-99999 の悪用で 4200 社が被害を受けました。",
        "ツール結果: CVE-2026-11111 の記事が 3 件見つかりました。",
        "最近の動向を教えて",
    )
    assert len(hits) == 1
    assert hits[0].field_name == "answer"
    assert hits[0].after is not None
    assert "(ツールの結果で確認できない値:" in hits[0].after
    assert "CVE-2026-99999" in hits[0].after


def test_values_in_tool_results_or_message_pass() -> None:
    """ツール結果または質問に含まれる識別子・数値は当たりにしない。"""
    hits = unsupported_in_answer(
        "CVE-2026-11111 に関連する記事が 3 件あります。",
        "ツール結果: 3 件ヒット。",
        "CVE-2026-11111 について教えて",
    )
    assert hits == []
