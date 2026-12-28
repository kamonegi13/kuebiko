"""中国語の見出しの素通し対策 (2026-11-28、出力監査 P14)。"""

from __future__ import annotations

from typing import Any

import pytest

from src.pipeline.summary import SummaryOutput, ungrounded_title_tokens
from src.pipeline.title_translation import ensure_japanese_title, title_grounding_policy
from src.tools.chinese_text import looks_chinese
from src.tools.llm_client import LLMResponse


@pytest.fixture(autouse=True)
def _legacy_flag_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TITLE_TRANSLATE_VIA_N", "0")


class TestLooksChinese:
    @pytest.mark.parametrize(
        "title",
        [
            "日本JAXA網站遭駭，2,000名用戶帳密外洩",  # 全角コンマ・非 JIS 漢字
            "袋鼠金融平臺遭外部攻擊,部分使用者個資外洩",  # 臺
            "逾400名科學家要求建立國際AI監管機構",  # 印なし・漢字 12 字以上
            "这个漏洞已被积极利用",  # 簡体字
            "研究人員揭露PHP重大漏洞，問題源自修補不夠完整",
            # 英字混在で漢字比率が 0.6 未満になる例
            "美國CISA警告思科、Fortinet、Veeam、SAP等22個漏洞遭積極利用",
        ],
    )
    def test_chinese_titles_are_detected(self, title: str) -> None:
        assert looks_chinese(title)

    @pytest.mark.parametrize(
        "title",
        [
            "日本の宇宙機関のサイトが侵害され 2,000 件の認証情報が流出",  # かな入り
            "第2回 米中中東対立会議",  # 漢字だけの短い日本語
            "Microsoft Patch Tuesday fixes 60 flaws",
            "",
            "ランサムウェア攻撃",
            "JAXA 侵害",  # 漢字 2 字
            "xKP Research 2026年7月月次報告:新規脆弱性 10,214 件、新規悪用 26 件",
        ],
    )
    def test_japanese_and_other_titles_are_not_flagged(self, title: str) -> None:
        assert not looks_chinese(title)


class _FakeLLM:
    def __init__(self, text: str = "", *, raises: bool = False) -> None:
        self._text = text
        self._raises = raises
        self.calls = 0
        self.prompts: list[str] = []
        self.model = "fake"

    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        self.calls += 1
        self.prompts.append(prompt)
        if self._raises:
            raise RuntimeError("down")
        return LLMResponse(text=self._text, model="fake")


def _summary(title_ja: str, summary: str = "") -> SummaryOutput:
    return SummaryOutput.model_construct(title_ja=title_ja, summary=summary)  # 見出しと要約のみ使用


async def _run(title: str, llm: _FakeLLM) -> str:
    out = await ensure_japanese_title(_summary(title), llm, article_id="a1")  # type: ignore[arg-type]
    return out.title_ja


@pytest.mark.asyncio
class TestEnsureJapaneseTitle:
    ZH = "日本JAXA網站遭駭，2,000名用戶帳密外洩"

    async def test_flag_off_leaves_title_and_does_not_call_llm(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "0")
        llm = _FakeLLM("JAXA のサイトが侵害され 2,000 件の認証情報が流出")
        assert await _run(self.ZH, llm) == self.ZH
        assert llm.calls == 0

    async def test_shadow_detects_but_keeps_title(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "shadow")
        llm = _FakeLLM("JAXA のサイトが侵害された")
        assert await _run(self.ZH, llm) == self.ZH
        assert llm.calls == 0

    async def test_on_replaces_chinese_title(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        llm = _FakeLLM("見出し: 「JAXA のサイトが侵害され、2,000 件の認証情報が流出」")
        assert await _run(self.ZH, llm) == "JAXA のサイトが侵害され、2,000 件の認証情報が流出"
        assert llm.calls == 1

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (
                "「新たな侵害」として販売の記録920万件、実は20年前のデータ",
                "「新たな侵害」として販売の記録920万件、実は20年前のデータ",
            ),
            (
                "Google、Chrome 157を公開 うち7件は「Critical」",
                "Google、Chrome 157を公開 うち7件は「Critical」",
            ),
            ("「前半」と「後半」の対立", "「前半」と「後半」の対立"),
            ("「見出し全体が括弧で囲まれている」。", "見出し全体が括弧で囲まれている"),
        ],
    )
    async def test_inner_paired_quotes_are_preserved(
        self, monkeypatch: pytest.MonkeyPatch, raw: str, expected: str
    ) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        assert await _run(self.ZH, _FakeLLM(raw)) == expected

    async def test_japanese_title_is_not_retried(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        llm = _FakeLLM("x")
        ja = "JAXA のサイトが侵害された"
        assert await _run(ja, llm) == ja
        assert llm.calls == 0

    async def test_untranslated_retry_result_is_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        llm = _FakeLLM("日本JAXA網站遭駭，用戶帳密外洩")
        assert await _run(self.ZH, llm) == self.ZH

    @pytest.mark.parametrize(
        "raw",
        [
            '{"title": "JAXA のサイトが侵害された"}',
            '{"answer": "JAXA のサイトが侵害された"}',
            '{"JAXA のサイトが侵害された"}',
        ],
    )
    async def test_single_value_json_is_unwrapped(
        self, monkeypatch: pytest.MonkeyPatch, raw: str
    ) -> None:
        # 本番の S モデル (s26r) は自由文の依頼でも値 1 つの JSON で包んで返す (12-11 実測 21/21)。
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        assert await _run(self.ZH, _FakeLLM(raw)) == "JAXA のサイトが侵害された"

    @pytest.mark.parametrize(
        "raw",
        [
            '{"title_ja": "JAXA のサイトが侵害された", "summary": "要約"}',
            '{"title": ["JAXA のサイトが侵害された"]}',
            '[{"title": "JAXA のサイトが侵害された"}]',
            '{"title": "JAXA',
        ],
    )
    async def test_other_json_shapes_are_rejected(
        self, monkeypatch: pytest.MonkeyPatch, raw: str
    ) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        assert await _run(self.ZH, _FakeLLM(raw)) == self.ZH

    async def test_llm_failure_keeps_title(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        assert await _run(self.ZH, _FakeLLM(raises=True)) == self.ZH


@pytest.mark.asyncio
class TestEnsureJapaneseTitleViaN:
    ZH = "日本全家便利商店網路列印服務遭駭,逾36萬筆列印資訊恐外洩"
    EN = "China strongly dissatisfied with Japan's ruling on GSDF officer"

    async def test_retry_routes_chinese_to_n_with_context_and_strips_period(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TITLE_TRANSLATE_VIA_N", "retry")
        s_llm = _FakeLLM("should not be called")
        n_llm = _FakeLLM("FamilyMart ネットプリント侵害、36万件超流出の可能性。")
        got = await ensure_japanese_title(
            _summary(self.ZH, "FamilyMart は 12 月 17 日にサービスを停止した。2 文目。"),
            s_llm,  # type: ignore[arg-type]
            article_id="a1",
            original_title=self.ZH,
            title_llm=n_llm,  # type: ignore[arg-type]
        )
        assert got.title_ja == "FamilyMart ネットプリント侵害、36万件超流出の可能性"
        assert s_llm.calls == 0
        assert n_llm.calls == 1
        assert "参考要約: FamilyMart は 12 月 17 日にサービスを停止した。" in n_llm.prompts[0]
        assert "2 文目" not in n_llm.prompts[0]
        assert "不自然な直訳語" in n_llm.prompts[0]
        assert "体言止め" in n_llm.prompts[0]

    async def test_retry_also_catches_untranslated_english_and_skips_translated(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TITLE_TRANSLATE_VIA_N", "retry")
        n_llm = _FakeLLM("中国、陸自幹部判決に強い不満")
        got = await ensure_japanese_title(
            _summary(self.EN, "中国政府は判決に不満を示した。"),
            _FakeLLM("x"),  # type: ignore[arg-type]
            article_id="a2",
            original_title=self.EN,
            title_llm=n_llm,  # type: ignore[arg-type]
        )
        assert got.title_ja == "中国、陸自幹部判決に強い不満"
        assert n_llm.calls == 1

        n_llm2 = _FakeLLM("x")
        got2 = await ensure_japanese_title(
            _summary("すでに日本語の見出し", "要約。"),
            _FakeLLM("x"),  # type: ignore[arg-type]
            article_id="a3",
            original_title=self.EN,
            title_llm=n_llm2,  # type: ignore[arg-type]
        )
        assert got2.title_ja == "すでに日本語の見出し"
        assert n_llm2.calls == 0

    async def test_all_translates_non_ja_original_even_when_s_translated(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TITLE_TRANSLATE_VIA_N", "all")
        n_llm = _FakeLLM("中国、中国大使館侵入の陸自幹部判決に不満")
        got = await ensure_japanese_title(
            _summary("中国、日本大使館侵入に不満", "中国大使館に侵入した事件。"),
            _FakeLLM("x"),  # type: ignore[arg-type]
            article_id="a4",
            original_title=self.EN,
            title_llm=n_llm,  # type: ignore[arg-type]
        )
        assert got.title_ja == "中国、中国大使館侵入の陸自幹部判決に不満"
        assert n_llm.calls == 1

    async def test_all_skips_japanese_original_and_has_title_false(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TITLE_TRANSLATE_VIA_N", "all")
        n_llm = _FakeLLM("unused")
        got_ja = await ensure_japanese_title(
            _summary("元から日本語の見出し", "要約。"),
            _FakeLLM("x"),  # type: ignore[arg-type]
            article_id="a5",
            original_title="元から日本語の見出し",
            title_llm=n_llm,  # type: ignore[arg-type]
        )
        assert got_ja.title_ja == "元から日本語の見出し"
        got_no_title = await ensure_japanese_title(
            _summary("投稿から作った見出し", "要約。"),
            _FakeLLM("x"),  # type: ignore[arg-type]
            article_id="a6",
            original_title="No title post",
            has_title=False,
            title_llm=n_llm,  # type: ignore[arg-type]
        )
        assert got_no_title.title_ja == "投稿から作った見出し"
        assert n_llm.calls == 0

    async def test_all_falls_back_to_summary_title_on_error_or_untranslated(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TITLE_TRANSLATE_VIA_N", "all")
        got_err = await ensure_japanese_title(
            _summary("S 枠の日本語見出し", "要約。"),
            _FakeLLM("x"),  # type: ignore[arg-type]
            article_id="a7",
            original_title=self.EN,
            title_llm=_FakeLLM(raises=True),  # type: ignore[arg-type]
        )
        assert got_err.title_ja == "S 枠の日本語見出し"
        got_raw = await ensure_japanese_title(
            _summary("S 枠の日本語見出し", ""),
            _FakeLLM("x"),  # type: ignore[arg-type]
            article_id="a8",
            original_title=self.EN,
            title_llm=_FakeLLM(self.EN),  # type: ignore[arg-type]
        )
        assert got_raw.title_ja == "S 枠の日本語見出し"


class TestTitleGroundingPolicy:
    def test_chinese_source_includes_summary_and_blocks_zh_fallback(self) -> None:
        grounding, fallback_ok = title_grounding_policy(
            article_title="微軟執行長Nadella籲AI資安防禦改按運算成本計價，降低企業防護支出",
            title_translated="Microsoft CEO Nadella 氏、AI セキュリティ防御を演算コスト課金へ",
            feed_title="iThome資安頻道",
            body_head="微軟執行長Satya Nadella於20日呼籲...",
            summary_text="Microsoft の Satya Nadella CEO は 12 月 20 日、...",
            trust_input_title=True,
            base_fallback_ok=True,
        )
        assert (
            ungrounded_title_tokens(
                "Microsoft CEO Nadella 氏、AI セキュリティ防御を演算コスト課金へ", grounding
            )
            == []
        )
        assert fallback_ok is False

    def test_chinese_source_still_blocks_fallback_even_with_ungrounded_brand(self) -> None:
        grounding, fallback_ok = title_grounding_policy(
            article_title="日本全家便利商店網路列印服務遭駭，逾36萬筆列印資訊恐外洩",
            title_translated="FamilyMart のネットプリントに不正アクセス、36 万件超流出の恐れ",
            feed_title="iThome資安頻道",
            body_head="日本全家便利商店網路列印服務遭駭...",
            summary_text="ファミリーマートのネットプリントサービスに不正アクセス。",
            trust_input_title=True,
            base_fallback_ok=True,
        )
        assert "familymart" in ungrounded_title_tokens(
            "FamilyMart のネットプリントに不正アクセス、36 万件超流出の恐れ", grounding
        )
        assert fallback_ok is False

    def test_chinese_source_allows_fallback_when_translated_is_still_chinese(self) -> None:
        _, fallback_ok = title_grounding_policy(
            article_title="微軟緊急修補已遭利用的新IIS零時差漏洞",
            title_translated="微軟緊急修補已遭利用的新IIS零時差漏洞",
            feed_title="iThome資安頻道",
            body_head="微軟緊急修補...",
            summary_text="Microsoft は修正パッチを公開した。",
            trust_input_title=True,
            base_fallback_ok=True,
        )
        assert fallback_ok is True

    def test_english_source_preserves_strict_hallucination_guard(self) -> None:
        grounding, fallback_ok = title_grounding_policy(
            article_title="BOFH: The PFY does something silly with printers again",
            title_translated="ロシア、Signal 偽装フィッシングを展開",
            feed_title="The Register",
            body_head="Today the PFY unplugged the printer.",
            summary_text="Signal を偽装したフィッシングの要約",
            trust_input_title=True,
            base_fallback_ok=True,
        )
        assert "signal" in ungrounded_title_tokens(
            "ロシア、Signal 偽装フィッシングを展開", grounding
        )
        assert fallback_ok is True


class TestTitleSystemFlag:
    """IS-07: TITLE_SYSTEM=1 で via_n 経路のみ学習時と同じ system 文を送る。"""

    @pytest.mark.asyncio
    async def test_via_n_sends_system_prompt_when_flag_enabled(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.pipeline.title_translation import TITLE_SYSTEM_ENV, TITLE_SYSTEM_PROMPT

        monkeypatch.setenv("TITLE_TRANSLATE_VIA_N", "all")
        monkeypatch.setenv(TITLE_SYSTEM_ENV, "1")
        captured: dict[str, Any] = {}

        class _FakeN:
            async def generate(self, prompt: str, **kwargs: Any) -> Any:
                captured["prompt"] = prompt
                captured["kwargs"] = kwargs
                return LLMResponse(text="Cisco、重大な脆弱性を修正", model="test")

        out = await ensure_japanese_title(
            _summary("Cisco fixes critical bug", "Cisco は修正を公開した。"),
            _FakeN(),  # type: ignore[arg-type]
            article_id="a1",
            original_title="Cisco fixes critical bug",
            title_llm=_FakeN(),  # type: ignore[arg-type]
        )
        assert out.title_ja == "Cisco、重大な脆弱性を修正"
        assert captured["kwargs"]["system"] == TITLE_SYSTEM_PROMPT

    @pytest.mark.asyncio
    async def test_via_n_omits_system_prompt_when_flag_off(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.pipeline.title_translation import TITLE_SYSTEM_ENV

        monkeypatch.setenv("TITLE_TRANSLATE_VIA_N", "all")
        monkeypatch.setenv(TITLE_SYSTEM_ENV, "0")
        captured: dict[str, Any] = {}

        class _FakeN:
            async def generate(self, prompt: str, **kwargs: Any) -> Any:
                captured["kwargs"] = kwargs
                return LLMResponse(text="Cisco、重大な脆弱性を修正", model="test")

        await ensure_japanese_title(
            _summary("Cisco fixes critical bug", "Cisco は修正を公開した。"),
            _FakeN(),  # type: ignore[arg-type]
            article_id="a1",
            original_title="Cisco fixes critical bug",
            title_llm=_FakeN(),  # type: ignore[arg-type]
        )
        assert "system" not in captured["kwargs"]

    @pytest.mark.asyncio
    async def test_s_retry_path_never_sends_title_system_prompt(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.pipeline.title_translation import TITLE_SYSTEM_ENV

        monkeypatch.setenv("TITLE_TRANSLATE_VIA_N", "0")
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        monkeypatch.setenv(TITLE_SYSTEM_ENV, "1")
        captured: dict[str, Any] = {}

        class _FakeS:
            async def generate(self, prompt: str, **kwargs: Any) -> Any:
                captured["kwargs"] = kwargs
                return LLMResponse(text="微軟、ゼロデイ脆弱性を修正", model="test")

        await ensure_japanese_title(
            _summary("微軟緊急修補零時差漏洞", "Microsoft は修正を公開した。"),
            _FakeS(),  # type: ignore[arg-type]
            article_id="a1",
            original_title="微軟緊急修補零時差漏洞",
        )
        assert "system" not in captured["kwargs"]
