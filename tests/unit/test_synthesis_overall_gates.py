"""状況総括の総括の関門と決定論の文 (名前・数・増減・控えめの語・確度・日本)。"""

from __future__ import annotations

from src.synthesis.grounded.overall_gates import (
    fallback_texts,
    gate_note,
    gate_one,
    gate_overall,
    trend_violation,
)
from src.synthesis.grounded.overall_inputs import (
    EntityChange,
    OverallInputs,
    PatternLine,
    StandingMove,
    classify,
)


def _inp(
    *,
    total: tuple[int, int | None] = (8, 3),
    japan: tuple[int, int | None] = (5, 4),
    comparable: bool = True,
    standing: tuple[StandingMove, ...] = (),
    confidence: str = "中確度",
) -> OverallInputs:
    return OverallInputs(
        period_type="daily",
        period_label="2026-11-27 00:00 〜 2026-11-27 19:30 JST",
        comparable=comparable,
        previous_note="前期間 2026-11-26 からの 20 時間分"
        if comparable
        else "記録が無いため比べない",
        history_windows=7,
        total=classify("動いた事案の総数", *total),
        keys=(classify("日本の侵害・情報漏えい", 5, 4),),
        s3=classify("深刻度 S3 の事案", 1, 1),
        japan=classify("日本の事案", *japan),
        patterns=(PatternLine("日本の侵害・情報漏えい", 5, 1),),
        s3_cases=("アルファ証券で顧客情報 12 万件が漏えい",),
        japan_cases=("アルファ証券で顧客情報 12 万件が漏えい", "ベータ銀行で不正アクセス"),
        japan_s3=1,
        entities=(EntityChange("actor", "actor:Fox Kitten", "Fox Kitten", "new"),),
        standing=standing,
        standing_total=9,
        confidence=confidence,
        small_sample=False,
    )


GOOD_OVERALL = "顧客情報の流出を伴う事案が中心で、公表が相次いでいる。"
GOOD_CHANGE = "Fox Kitten のような新規主体への注意が要る。"
GOOD_JAPAN = "日本ではアルファ証券の事案など、同種の公表に備える必要がある。"


def test_good_fields_pass_unchanged() -> None:
    out = gate_overall(GOOD_OVERALL, GOOD_CHANGE, GOOD_JAPAN, _inp())
    assert out.replaced == {}
    assert (
        out.overall == "今期は動いた事案 8 件のうち、日本の侵害・情報漏えいが 5 件で最も多かった。"
    )
    assert out.overall_note == GOOD_OVERALL
    assert out.overall_with_confidence == (
        out.overall.rstrip("。") + " (帰属・見立ての確度中央値: 中確度)。" + GOOD_OVERALL
    )
    assert "動いた事案の総数は 3 件から 8 件に増加した。" in out.change
    assert out.change.endswith(GOOD_CHANGE)
    assert out.japan == f"日本では 5 件の事案が動いた (うち S3 1 件)。{GOOD_JAPAN}"


def test_gate_note_drops_counts_ranks_comparisons_and_trends() -> None:
    inp = _inp()
    for bad in (
        "そのうち 5 件は深刻度 S3 とされる。",
        "日本の侵害が最も多かった。",
        "前期間より活発になった。",
        "件数の差は小さい。",
        "比べない判断とした。",
        "攻撃が増加している。",
        "継続的な傾向がある。",
    ):
        note, reason = gate_note("overall", bad, inp)
        assert note == "" and reason == "quant", bad
    assert gate_note("change", "", inp) == ("", "")
    out = gate_overall("そのうち 5 件は S3。", "", "", inp)
    assert out.replaced == {"overall": "quant"}
    assert out.overall_note == ""
    assert "日本の侵害・情報漏えいが 5 件で最も多かった。" in out.overall


def test_invented_name_is_replaced() -> None:
    text, reason = gate_one("japan", "日本ではガンマ電機も狙われた。", _inp())
    assert text is None and reason == "grounding"


def test_invented_number_is_replaced() -> None:
    text, reason = gate_one("overall", "今期は 42 件の事案が動いた。", _inp())
    assert text is None and reason == "grounding"


def test_trend_word_without_backing_is_replaced() -> None:
    # 日本の事案は 5 対 4 = 差は小さい。総数の増加はあるが「減少」の裏付けは無い
    assert trend_violation("日本の事案は減少した。", _inp())
    assert not trend_violation("動いた事案の総数は増加した。", _inp())
    assert trend_violation("海外の悪用は 0 件で前期間の 1 件から減り、差は小さい。", _inp())


def test_trend_word_is_replaced_when_no_comparison_is_a_trend() -> None:
    inp = _inp(total=(4, 3))
    text, reason = gate_one("change", "前期間より事案が増加した。", inp)
    assert text is None and reason == "trend"


def test_trend_word_allowed_when_standing_answer_says_it() -> None:
    move = StandingMove(
        "日本の組織への攻撃は悪化しているか", "強まった", "", "中確度", "悪化している"
    )
    inp = _inp(total=(4, 3), standing=(move,))
    assert not trend_violation("常設の問いでは悪化しているとの答えが強まった。", inp)


def test_tendency_word_only_with_negation() -> None:
    inp = _inp(total=(4, 3))
    assert trend_violation("侵害が続く傾向にある。", inp)
    assert not trend_violation("差は小さく、傾向とは言えない。", inp)


def test_hedge_required_when_nothing_is_a_trend() -> None:
    inp = _inp(total=(4, 3))
    text, reason = gate_one("change", "前期間と同じく日本の侵害・情報漏えいが中心だった。", inp)
    assert text is None and reason == "hedge"
    ok, _ = gate_one("change", "前期間と比べ件数の差は小さい。", inp)
    assert ok is not None


def test_confidence_words_are_not_written_by_the_model() -> None:
    assert gate_one("overall", "今期は日本の侵害・情報漏えいが中心だった。", _inp())[1] == ""
    assert (
        gate_one("overall", "今期は日本の侵害・情報漏えいが中心だった (中確度)。", _inp())[1]
        == "confidence"
    )
    assert gate_one("japan", "日本では 5 件が動いた (低確度)。", _inp())[1] == "confidence"


def test_listing_many_named_cases_is_replaced() -> None:
    inp = _inp()
    from dataclasses import replace

    many = replace(
        inp, japan_cases=("アルファ証券で漏えい", "ベータ銀行で不正アクセス", "ガンマ商事で侵害")
    )
    text = "日本ではアルファ証券、ベータ銀行、ガンマ商事で漏えいが公表された。"
    assert gate_one("japan", text, many)[1] == "listing"
    assert (
        gate_one("japan", "日本ではアルファ証券、ベータ銀行で漏えいが公表された。", many)[1] == ""
    )


def test_japan_field_must_mention_japan() -> None:
    assert gate_one("japan", "国内の 5 件が動いた。", _inp())[1] == "japan"


def test_banned_and_empty() -> None:
    assert gate_one("overall", "", _inp())[1] == "empty"
    assert gate_one("overall", "明らかに侵害が中心だ。", _inp())[1] == "banned"


def test_long_field_is_trimmed_to_max_sentences() -> None:
    text, _ = gate_one("japan", "日本では 5 件が動いた。日本では続報がある。", _inp())
    assert text == "日本では 5 件が動いた。"


def test_fallback_uses_only_inputs() -> None:
    out = fallback_texts(_inp(), "llm_failed")
    assert (
        out.overall == "今期は動いた事案 8 件のうち、日本の侵害・情報漏えいが 5 件で最も多かった。"
    )
    assert "動いた事案の総数は 3 件から 8 件に増加した" in out.change
    assert "直近 7 期間の抽出記録に無かった Fox Kitten が挙がった" in out.change
    assert out.japan == "日本では 5 件の事案が動いた (うち S3 1 件)。"
    assert set(out.replaced) == {"overall", "change", "japan"}


def test_fallback_without_comparison_states_why() -> None:
    out = fallback_texts(_inp(total=(8, None), japan=(0, None), comparable=False))
    assert out.change.startswith("記録が無いため比べない。")
    assert out.japan == "日本の組織に直接関わる動きは今期の材料に無い。"


def test_fallback_mentions_japan_standing_move() -> None:
    move = StandingMove(
        "日本の組織に対する金銭目的は悪化しているか",
        "拡大",
        "",
        "中確度",
        "直接証拠は依然として無い。",
    )
    out = fallback_texts(_inp(standing=(move,)))
    assert (
        "常設の問い「日本の組織に対する金銭目的は悪化しているか」の記録を更新 (中確度): "
        "直接証拠は依然として無い。" in out.japan
    )
    assert "拡大" not in out.japan


def test_fallback_overall_picks_max_count_and_handles_ties() -> None:
    from dataclasses import replace

    overseas_top = replace(
        _inp(total=(13, None), comparable=False),
        patterns=(
            PatternLine("日本の侵害・情報漏えい", 2, 2),
            PatternLine("海外の侵害・情報漏えい", 7, 1),
        ),
    )
    assert "海外の侵害・情報漏えいが 7 件で最も多かった" in fallback_texts(overseas_top).overall
    tied = replace(
        _inp(total=(10, None), comparable=False),
        patterns=(
            PatternLine("日本の侵害・情報漏えい", 4, 1),
            PatternLine("海外の侵害・情報漏えい", 4, 1),
        ),
    )
    assert (
        "日本の侵害・情報漏えい・海外の侵害・情報漏えいが各 4 件で多かった"
        in fallback_texts(tied).overall
    )


def test_non_comparable_change_rejects_flat_words_and_requires_non_comparable_hedge() -> None:
    inp = _inp(total=(4, None), comparable=False)
    for bad in (
        "前期間との比較では差は小さい。",
        "件数は比べないが同程度だった。",
        "前期間と同数だった。",
    ):
        text, reason = gate_one("change", bad, inp)
        assert text is None and reason == "hedge", bad
    ok, reason = gate_one("change", "集計の長さが違うため比べない。", inp)
    assert ok is not None and reason == ""


def test_overall_must_not_carry_the_comparison() -> None:
    text = "今期は日本の侵害・情報漏えいが中心で、前期間より 5 件多い。"
    assert gate_one("overall", text, _inp())[1] == "comparison_in_overall"


def test_fallback_change_names_only_new_actors() -> None:
    from dataclasses import replace

    inp = replace(
        _inp(),
        entities=(
            EntityChange("vector", "technique:T1190", "T1190 Exploit", "new"),
            EntityChange("actor", "actor:Fox Kitten", "Fox Kitten", "new"),
        ),
    )
    out = fallback_texts(inp)
    assert "Fox Kitten" in out.change and "T1190" not in out.change


def test_generic_katakana_in_titles_and_summary_do_not_trigger_grounding_or_listing() -> None:
    from dataclasses import replace

    inp = replace(
        _inp(),
        japan_cases=(
            "アルファ社のメール配信でメールアドレスが漏えい",
            "ベータ社でメールアドレスが漏えい",
            "ガンマ社が管理するインフラへ不正アクセス",
        ),
    )
    ok_overall, reason_overall = gate_one(
        "overall", "今期はオンラインサービスへの不正アクセスが中心だった。", inp
    )
    ok_japan, reason_japan = gate_one(
        "japan", "日本ではインフラやメールアドレスの管理状況を確認すべきである。", inp
    )
    assert ok_overall is not None and reason_overall == ""
    assert ok_japan is not None and reason_japan == ""


def test_shared_high_frequency_terms_do_not_count_as_distinct_named_cases() -> None:
    from dataclasses import replace

    inp = replace(
        _inp(),
        japan_cases=(
            "アルファ社でランサムウェア被害",
            "ベータ社でランサムウェア感染",
            "ガンマ社でランサムウェア確認",
        ),
    )
    ok_japan, reason_japan = gate_one(
        "japan", "日本ではランサムウェアによる被害の公表が続いている。", inp
    )
    assert ok_japan is not None and reason_japan == ""
    # 固有の 3 社を名指しすれば従来どおり listing で落ちる
    bad_japan, bad_reason = gate_one(
        "japan", "日本ではアルファ、ベータ、ガンマが被害を公表した。", inp
    )
    assert bad_japan is None and bad_reason == "listing"


def test_confidence_paraphrase_is_rejected() -> None:
    inp = _inp()
    # 末尾の確度言い換え節だけを除去し、前段の有用な含意文は残す
    cleaned, reason = gate_note(
        "japan", "日本では外部サービス経由の流出に注意が必要だが、後者の確度は低い。", inp
    )
    assert reason == "" and "外部サービス経由の流出に注意が必要。" in cleaned
    assert "確度は低" not in cleaned
    # 文中の確度言い換えや明示的な確度語は従来どおり落とす
    mid, mid_reason = gate_note("japan", "確度は低いものの、日本では管理確認が重要である。", inp)
    assert mid == "" and mid_reason == "confidence"


def test_pattern_note_allows_two_concrete_sentences_using_details() -> None:
    from dataclasses import replace

    inp = replace(
        _inp(),
        s3_details=("アルファ証券で漏えい — 決済ページへのスキマー設置が確認された",),
    )
    text = (
        "決済ページへのスキマー設置を通じた情報窃取が目立った。"
        "アルファ証券では顧客情報に関わる不正が公表された。"
    )
    note, reason = gate_note("overall", text, inp)
    assert reason == "" and "スキマー設置" in note and "アルファ証券" in note


def test_redundant_entity_echo_is_dropped_while_insight_passes() -> None:
    from dataclasses import replace

    inp = replace(
        _inp(),
        entities=(
            EntityChange("actor", "actor:RTCGnaw", "RTCGnaw", "new"),
            EntityChange("actor", "actor:dprk_rgb", "DPRK RGB", "new"),
        ),
    )
    echo, echo_reason = gate_note(
        "change", "直近7期間に無かった主体として RTCGnaw、DPRK RGB が挙がった。", inp
    )
    assert echo == "" and echo_reason == "echo"
    insight, ok_reason = gate_note(
        "change", "RTCGnaw は顧客情報の流出を伴う事案に関わった主体である。", inp
    )
    assert insight != "" and ok_reason == ""
    out = gate_overall(
        GOOD_OVERALL,
        "直近7期間に無かった主体として RTCGnaw、DPRK RGB が挙がった。",
        GOOD_JAPAN,
        inp,
    )
    assert out.entity_note == ""
    assert out.replaced["change"] == "echo"
    assert out.overall_note == GOOD_OVERALL
    assert out.japan_note == GOOD_JAPAN


def test_unknown_region_is_never_most_frequent() -> None:
    from dataclasses import replace

    from src.synthesis.grounded.overall_gates import fallback_overall
    from src.synthesis.grounded.overall_inputs import PatternLine
    from src.synthesis.grounded.patterns import REGION_JAPAN, REGION_UNKNOWN

    mixed = replace(
        _inp(),
        patterns=(
            PatternLine("侵害・情報漏えい (国の記載なし)", 9, 1, REGION_UNKNOWN),
            PatternLine("日本の侵害・情報漏えい", 3, 1, REGION_JAPAN),
        ),
    )
    text_mixed = fallback_overall(mixed)
    assert "日本の侵害・情報漏えい" in text_mixed
    assert "国の記載なし" not in text_mixed

    only_unknown = replace(
        _inp(),
        patterns=(PatternLine("侵害・情報漏えい (国の記載なし)", 5, 0, REGION_UNKNOWN),),
    )
    text_unknown = fallback_overall(only_unknown)
    assert "同じ地域・種別にまとまる動きは無かった" in text_unknown
    assert "国の記載なし" not in text_unknown
