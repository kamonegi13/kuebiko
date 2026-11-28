"""和訳の見出しが中国語のまま残ったときの 1 回の作り直し (2026-11-28、出力監査 P14)。

要約の LLM が台湾の媒体の見出しを訳さず、漢字だから日本語とみなして素通しする
(``title_ja`` が中国語のまま配信・ブリーフに出る)。決定論の判定 (``looks_chinese``) で
検出し、見出しだけを訳す短い呼び出しを 1 回だけ行う。結果にかなが無ければ採らない。

旗 ``TITLE_ZH_RETRY``: ``0`` (既定・従来) / ``shadow`` (検出してログ ``title_zh_untranslated`` のみ)
/ ``1`` (作り直して差し替える)。作り直しの失敗は握って従来の見出しのまま続ける。
"""

from __future__ import annotations

import os

from src.logging_config import get_logger
from src.pipeline.summary import TITLE_JA_MAX, SummaryOutput, _has_japanese_kana
from src.tools.chinese_text import looks_chinese
from src.tools.llm_client import LLMClient

_log = get_logger(__name__)

TITLE_ZH_RETRY_ENV = "TITLE_ZH_RETRY"
_MAX_TOKENS = 200
_PROMPT = (
    "次のサイバーセキュリティ記事の見出しを、自然な日本語の見出し 1 行に翻訳してください。\n"
    "固有名詞・製品名・CVE 番号・数字はそのまま残し、説明や引用符は付けず、"
    "見出しの文字列だけを出力してください。\n\n見出し: {title}"
)


def _mode() -> str:
    raw = os.environ.get(TITLE_ZH_RETRY_ENV, "0").strip().lower()
    if raw == "shadow":
        return "shadow"
    return "1" if raw in ("1", "on", "true") else "0"


def _clean_line(text: str | None) -> str:
    """応答の先頭の 1 行から前後の引用符・「見出し:」の前置きを除く (長さは見出しの上限まで)。"""
    lines = (text or "").strip().splitlines()
    line = lines[0].strip() if lines else ""
    line = line.removeprefix("見出し:").removeprefix("見出し：").strip().strip("「」\"'")
    return line[:TITLE_JA_MAX]


async def ensure_japanese_title(
    summary: SummaryOutput, llm: LLMClient, *, article_id: str
) -> SummaryOutput:
    """``summary.title_ja`` が中国語のままなら見出しだけを訳し直した要約を返す。"""
    mode = _mode()
    title = (summary.title_ja or "").strip()
    if mode == "0" or not looks_chinese(title):
        return summary
    _log.info("title_zh_untranslated", article_id=article_id, mode=mode)
    if mode != "1":
        return summary
    try:
        resp = await llm.generate(
            _PROMPT.format(title=title), temperature=0.0, max_tokens=_MAX_TOKENS, think=False
        )
    except Exception as e:  # noqa: BLE001 — 見出しの作り直しの失敗で要約全体は落とさない
        _log.warning("title_zh_retry_failed", article_id=article_id, error=type(e).__name__)
        return summary
    fixed = _clean_line(resp.text)
    if (
        not fixed
        or fixed.startswith(("{", "["))
        or not _has_japanese_kana(fixed)
        or looks_chinese(fixed)
    ):
        _log.info("title_zh_retry_rejected", article_id=article_id)
        return summary
    _log.info("title_zh_retry_applied", article_id=article_id)
    return summary.model_copy(update={"title_ja": fixed})


__all__ = ["TITLE_ZH_RETRY_ENV", "ensure_japanese_title"]
