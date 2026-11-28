"""中国語の見出しの素通し対策 (2026-11-28、出力監査 P14)。"""

from __future__ import annotations

from typing import Any

import pytest

from src.pipeline.summary import SummaryOutput
from src.pipeline.title_translation import ensure_japanese_title
from src.tools.chinese_text import looks_chinese
from src.tools.llm_client import LLMResponse


class TestLooksChinese:
    @pytest.mark.parametrize(
        "title",
        [
            "日本JAXA網站遭駭，2,000名用戶帳密外洩",  # 全角コンマ・非 JIS 漢字
            "袋鼠金融平臺遭外部攻擊,部分使用者個資外洩",  # 臺
            "逾400名科學家要求建立國際AI監管機構",  # 印なし・漢字 12 字以上
            "这个漏洞已被积极利用",  # 簡体字
            "研究人員揭露PHP重大漏洞，問題源自修補不夠完整",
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
        ],
    )
    def test_japanese_and_other_titles_are_not_flagged(self, title: str) -> None:
        assert not looks_chinese(title)


class _FakeLLM:
    def __init__(self, text: str = "", *, raises: bool = False) -> None:
        self._text = text
        self._raises = raises
        self.calls = 0
        self.model = "fake"

    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        self.calls += 1
        if self._raises:
            raise RuntimeError("down")
        return LLMResponse(text=self._text, model="fake")


def _summary(title_ja: str) -> SummaryOutput:
    return SummaryOutput.model_construct(title_ja=title_ja)  # 見出し以外は使わない


async def _run(title: str, llm: _FakeLLM) -> str:
    out = await ensure_japanese_title(_summary(title), llm, article_id="a1")  # type: ignore[arg-type]
    return out.title_ja


@pytest.mark.asyncio
class TestEnsureJapaneseTitle:
    ZH = "日本JAXA網站遭駭，2,000名用戶帳密外洩"

    async def test_flag_off_leaves_title_and_does_not_call_llm(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("TITLE_ZH_RETRY", raising=False)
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

    async def test_json_shaped_result_is_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        llm = _FakeLLM('{"title_ja": "JAXA のサイトが侵害された"}')
        assert await _run(self.ZH, llm) == self.ZH

    async def test_llm_failure_keeps_title(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TITLE_ZH_RETRY", "1")
        assert await _run(self.ZH, _FakeLLM(raises=True)) == self.ZH
