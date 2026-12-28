"""CT-12 記事見出し反復フォールバックと独り言括弧除去のテスト。"""

from __future__ import annotations

from datetime import date

from src.content_gates.article_fields import (
    check_omission_remarks,
    event_weekday_hits,
    fallback_looped_title,
    looped_unit,
    strip_omission_remarks,
)


def test_repeated_word_title_falls_back_to_original() -> None:
    """同じ語が 3 回以上連続する見出しは原題へ戻す。原題が空・反復時は 1 回だけ残す。"""
    looped = "脆弱性脆弱性脆弱性脆弱性脆弱性"
    fixed, hits = fallback_looped_title(looped, "Critical Vulnerability Patched")
    assert fixed == "Critical Vulnerability Patched"
    assert len(hits) == 1
    assert hits[0].field_name == "title_ja"

    fixed_no_orig, hits2 = fallback_looped_title(looped, "")
    assert fixed_no_orig == "脆弱性"
    assert len(hits2) == 1

    fixed_loop_orig, _ = fallback_looped_title(looped, "警報警報警報")
    assert fixed_loop_orig == "脆弱性"


def test_laughter_is_not_a_loop() -> None:
    """1 種類の文字だけの反復 (ハハハ / wwww) はループとみなさない。"""
    assert looped_unit("ハハハハハ事件") == ""
    assert looped_unit("あああああ") == ""
    fixed, hits = fallback_looped_title("ハハハハハ事件", "Original")
    assert fixed == "ハハハハハ事件"
    assert hits == []


def test_repeated_digits_are_not_a_loop() -> None:
    """数字列の連続はループとみなさない。"""
    assert looped_unit("エラーコード 10101010 を修正") == ""
    assert looped_unit("CVE-2026-121212") == ""


def test_omission_remark_is_removed() -> None:
    """括弧内の「本文に記述がない・省略した」型の独り言を消す。"""
    src1 = "ランサムウェアの被害が発生した。（本文に被害額の記述がないため省略）"
    after1, hits1 = check_omission_remarks(src1, field_name="summary")
    assert after1 == "ランサムウェアの被害が発生した。"
    assert len(hits1) == 1
    assert hits1[0].field_name == "summary"

    src2 = "侵入経路は調査中。(要約では詳細を割愛)"
    after2, hits2 = check_omission_remarks(src2, field_name="analyst_note")
    assert after2 == "侵入経路は調査中。"
    assert len(hits2) == 1
    assert hits2[0].field_name == "analyst_note"


def test_ordinary_parenthesis_is_kept() -> None:
    """通常の補足括弧はそのまま残す。"""
    text = "標的型攻撃 (APT28 による作戦) が確認された。（米国 CISA 発表）"
    after, hits = check_omission_remarks(text)
    assert after == text
    assert hits == []


def test_text_is_never_emptied() -> None:
    """括弧を消すと空になる場合は元の文を残す。"""
    only_remark = "（本文に記述がないため省略した）"
    assert strip_omission_remarks(only_remark) == only_remark
    after, hits = check_omission_remarks(only_remark)
    assert after == only_remark
    assert hits == []


def test_sole_weekday_is_resolved_before_publication() -> None:
    """本文の曜日が 1 種類だけで発生日の曜日と食い違うとき、公開日以前の最近日を after に入れる。"""
    # 2026-12-25 = Friday, 2026-12-24 = Thursday
    hits = event_weekday_hits(
        "2026-12-25",
        "day",
        "The breach was discovered on Thursday after anomalous logins.",
        date(2026, 12, 25),
    )
    assert len(hits) == 1
    assert hits[0].rule == "weekday_mismatch"
    assert hits[0].after == "2026-12-24"


def test_two_weekdays_are_only_recorded() -> None:
    """本文に 2 種類以上の曜日がある場合は after=None で記録のみにする。"""
    hits = event_weekday_hits(
        "2026-12-25",
        "day",
        "Intrusion began on Tuesday and was contained on Thursday.",
        date(2026, 12, 25),
    )
    assert len(hits) == 1
    assert hits[0].after is None


def test_yesterday_word_is_skipped() -> None:
    """本文に today/yesterday/今日/昨日 がある場合は相対日として対象外。"""
    assert (
        event_weekday_hits(
            "2026-12-25",
            "day",
            "Yesterday's outage began on Thursday evening.",
            date(2026, 12, 25),
        )
        == []
    )
    assert (
        event_weekday_hits(
            "2026-12-25",
            "day",
            "昨日の木曜日に侵入が確認された。",
            date(2026, 12, 25),
        )
        == []
    )


def test_matching_weekday_passes() -> None:
    """本文の曜日と保存日付の曜日が一致していれば当たりにしない。"""
    assert (
        event_weekday_hits(
            "2026-12-24",
            "day",
            "木曜日に侵害が発生した。",
            date(2026, 12, 25),
        )
        == []
    )
