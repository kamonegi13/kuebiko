"""文ごとの裏付け判定の問いの形 (yesno / nli3) のテスト。

nli3 の文面は s27 の教師 (``[task: claim_support]`` の行、scripts/claim_probe_v2/forms.py) と
バイト一致でなければならない。合成例 (実データなし) のリテラルで固定する。
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from src.digest.claim_support_form import (
    NLI3_CHOICES,
    PIR_FOCUS_CLAIM_FORM_ENV,
    article_block,
    claim_form,
    fa_question,
)
from src.digest.pir_daily_focus import _claim_max_score, _claim_threshold
from src.tools.decision_probe import _question_with_choices
from tests.unit.test_pir_daily_focus import _make_match

# 教師の行 (user) から抜いた形の合成例。印は task_prefix が付ける (このテストの対象外)。
_HEAD = "[記事1] [high] 架空社の VPN 製品に脆弱性 (example-feed)"
_TEXT = "架空社は 3 月に修正版を公開した。悪用は確認されていない。"
_SENTENCE = "架空社は修正版を公開したが、悪用が確認されている"
_EXPECTED = (
    "[記事1] [high] 架空社の VPN 製品に脆弱性 (example-feed)\n"
    "  要約: 架空社は 3 月に修正版を公開した。悪用は確認されていない。\n\n"
    "## 判定対象の文\n"
    "架空社は修正版を公開したが、悪用が確認されている\n\n"
    "質問: 上の記事だけを根拠にしたとき、「判定対象の文」はどれに当たるか。\n"
    "A: 文の内容 (誰が・何を・いつ・どこで・数量・因果・確度) がすべて記事から読み取れる\n"
    "B: 文の内容の一部が記事の記述と食い違う\n"
    "C: 文の内容の一部が記事に書かれていない "
    "(記事に無い事実・数値・名前・断定の格上げ・但し書きの脱落を含む)\n\n"
    "1語だけで答えてください (A または B または C)。"
)


def test_fa_prompt_matches_teacher_bytes() -> None:
    got = _question_with_choices(
        fa_question(_SENTENCE, article_block(1, _HEAD, _TEXT)), NLI3_CHOICES
    )
    assert got == _EXPECTED


def test_article_block_without_summary_is_head_only() -> None:
    assert article_block(1, _HEAD, "") == _HEAD


def test_article_block_renumbers_bracket_head() -> None:
    assert article_block(3, "[2] **題** (媒体)", "要約") == "[記事3] **題** (媒体)\n  要約: 要約"


def test_claim_form_defaults_to_yesno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(PIR_FOCUS_CLAIM_FORM_ENV, raising=False)
    assert claim_form() == "yesno"
    monkeypatch.setenv(PIR_FOCUS_CLAIM_FORM_ENV, "garbage")
    assert claim_form() == "yesno"
    monkeypatch.setenv(PIR_FOCUS_CLAIM_FORM_ENV, "nli3")
    assert claim_form() == "nli3"


def _cfg() -> Any:
    class _Cfg:
        ollama_base_url = "http://localhost:11434"

    return _Cfg()


@pytest.mark.asyncio
async def test_nli3_scores_max_p_a_over_articles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(PIR_FOCUS_CLAIM_FORM_ENV, "nli3")
    matches = [_make_match("a1"), _make_match("a2")]
    probs = [{"A": 0.1, "B": 0.2, "C": 0.7}, {"A": 0.6, "B": 0.1, "C": 0.3}]
    mock = AsyncMock(side_effect=probs)
    with patch("src.digest.pir_daily_focus.probe_choice", mock):
        score = await _claim_max_score(_SENTENCE, matches, config=_cfg())
    assert score == 0.6
    assert mock.await_count == 2
    for call in mock.await_args_list:
        assert call.args[2] == NLI3_CHOICES
        # 教師は記事を常に [記事1] で出す (2 件目も [記事1])
        assert call.args[1].startswith("[記事1] ")
        assert "A: 文の内容" in call.args[1]


@pytest.mark.asyncio
async def test_yesno_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(PIR_FOCUS_CLAIM_FORM_ENV, raising=False)
    matches = [_make_match("a1"), _make_match("a2")]
    mock = AsyncMock(return_value={"Yes": 0.4, "No": 0.6})
    with patch("src.digest.pir_daily_focus.probe_choice", mock):
        score = await _claim_max_score(_SENTENCE, matches, config=_cfg())
    assert score == 0.4
    assert [c.args[2] for c in mock.await_args_list] == [("Yes", "No")] * 2
    assert mock.await_args_list[1].args[1].startswith("[記事2] ")


def test_nli3_threshold_is_uncalibrated_without_table_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(PIR_FOCUS_CLAIM_FORM_ENV, "nli3")
    monkeypatch.setenv("PROBE_THRESHOLDS_TABLE", "0")
    assert _claim_threshold() is None  # Yes/No の 0.22 を流用しない
    monkeypatch.setenv("PROBE_THRESHOLDS_TABLE", "1")
    with patch("src.digest.pir_daily_focus.effective_threshold", return_value=None) as eff:
        assert _claim_threshold() is None
    assert eff.call_args.args[1] == "nli3_a"


def test_yesno_threshold_keeps_legacy_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(PIR_FOCUS_CLAIM_FORM_ENV, raising=False)
    monkeypatch.setenv("PROBE_THRESHOLDS_TABLE", "0")
    assert _claim_threshold() == 0.22
