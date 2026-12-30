"""和訳の見出しが中国語のまま残ったときの 1 回の作り直し (2026-11-28、出力監査 P14)。

要約の LLM が台湾の媒体の見出しを訳さず、漢字だから日本語とみなして素通しする
(``title_ja`` が中国語のまま配信・ブリーフに出る)。決定論の判定 (``looks_chinese``) で
検出し、見出しだけを訳す短い呼び出しを 1 回だけ行う。結果にかなが無ければ採らない。

旗 ``TITLE_ZH_RETRY``: ``0`` (既定・従来) / ``shadow`` (検出してログ ``title_zh_untranslated`` のみ)
/ ``1`` (作り直して差し替える)。作り直しの失敗は握って従来の見出しのまま続ける。
"""

from __future__ import annotations

import json
import re

from src.logging_config import get_logger
from src.pipeline.summary import TITLE_JA_MAX, SummaryOutput, _has_japanese_kana
from src.tools import env
from src.tools.chinese_text import looks_chinese
from src.tools.llm_client import LLMClient
from src.tools.llm_truncation import watch_truncation

_log = get_logger(__name__)

TITLE_ZH_RETRY_ENV = "TITLE_ZH_RETRY"
TITLE_TRANSLATE_VIA_N_ENV = "TITLE_TRANSLATE_VIA_N"
TITLE_SYSTEM_ENV = "TITLE_SYSTEM"
TITLE_SYSTEM_PROMPT = (
    "あなたは CTI (サイバー脅威インテリジェンス) アナリスト向けの翻訳者です。"
    "指示に従い自然な日本語の見出し 1 行のみを出力してください。"
)
_MAX_TOKENS = 200
_CTX_MAX_CHARS = 180
_PROMPT = (
    "次のサイバーセキュリティ記事の見出しを、体言止めや簡潔なニュース見出し調で"
    "自然な日本語 1 行に翻訳してください (60 字目安、文末の句点は付けない)。\n"
    "固有名詞・製品名・CVE 番号・数字はそのまま残し、説明や引用符は付けず、"
    "見出しの文字列だけを出力してください。\n\n見出し: {title}"
)
_CTX_PROMPT = (
    "次のサイバーセキュリティ記事の見出しを、体言止めや簡潔なニュース見出し調で"
    "自然な日本語 1 行に翻訳してください (60 字目安、文末の句点は付けない)。\n"
    "固有名詞・製品名・CVE 番号・数字はそのまま残し、参考要約は固有名詞・社名の補足・"
    "多義語の特定にのみ参照してください (要約文中に不自然な直訳語があればそのまま写さず"
    "自然な日本語に改める)。説明や引用符は付けず、見出しの文字列だけを出力してください。\n\n"
    "見出し: {title}\n参考要約: {ctx}"
)


def _mode() -> str:
    raw = env.flag(TITLE_ZH_RETRY_ENV, "1").strip().lower()
    if raw == "shadow":
        return "shadow"
    return "1" if raw in ("1", "on", "true") else "0"


def _via_n_mode() -> str:
    """``TITLE_TRANSLATE_VIA_N``: ``0`` (従来) / ``retry`` / ``all``。"""
    raw = env.flag(TITLE_TRANSLATE_VIA_N_ENV, "all").strip().lower()
    if raw in ("all", "retry"):
        return raw
    return "0"


def _title_system_enabled() -> bool:
    """IS-07: 旗 ``TITLE_SYSTEM=1`` で via_n 経路へ学習時と同じ system 文を送る (既定 1)。"""
    return env.flag(TITLE_SYSTEM_ENV, "1").strip().lower() in ("1", "on", "true")


def _first_sentence(text: str | None) -> str:
    parts = re.split(r"(?<=。)", (text or "").strip(), maxsplit=1)
    return parts[0].strip()[:_CTX_MAX_CHARS]


def _resolve_n_translator() -> LLMClient:
    from src.config_loader import AppConfig
    from src.tools.model_tiers import Step, build_llm_for

    return build_llm_for(Step.ARTICLE_TRANSLATE, AppConfig())


def _needs_non_ja_retry(original_title: str, title_ja: str, *, has_title: bool) -> bool:
    if looks_chinese(title_ja):
        return True
    orig = original_title.strip()
    return (
        has_title
        and bool(orig)
        and not _has_japanese_kana(orig)
        and title_ja.strip() == orig
        and any(ch.isalpha() for ch in orig)
    )


_BARE_JSON_STRING = re.compile(r'\{\s*"([^"{}]+)"\s*\}')


def _unwrap_single_value_json(text: str) -> str:
    """値が 1 つの文字列だけの JSON (``{"title": "…"}`` / ``{"…"}``) なら中身を返す。

    本番の S モデルは JSON の出力だけを学習しているため、自由文の依頼でも見出しを値 1 つの
    JSON で包み、鍵の名前は回ごとに違う (2026-12-11 実測: 21 件すべて)。複数の欄を持つ JSON
    (要約そのもの)・配列・壊れた JSON は包みとみなさず、そのまま返す (後段の検査で捨てる)。
    """
    stripped = text.strip()
    if not stripped.startswith("{"):
        return text
    try:
        obj = json.loads(stripped)
    except ValueError:
        bare = _BARE_JSON_STRING.fullmatch(stripped)
        return bare.group(1) if bare else text
    if isinstance(obj, dict) and len(obj) == 1:
        (value,) = obj.values()
        if isinstance(value, str):
            return value
    return text


def _strip_outer_quotes(line: str) -> str:
    """行全体を囲む対になった引用符だけを外す (見出し内の「…」「…」は壊さない)。"""
    for lo, hi in (("「", "」"), ('"', '"'), ("'", "'")):
        if len(line) < 2 or not (line.startswith(lo) and line.endswith(hi)):
            continue
        inner = line[1:-1]
        if lo == hi:
            if hi not in inner:
                line = inner.strip()
            continue
        depth = 0
        wraps_all = True
        for idx, ch in enumerate(line[:-1]):
            if ch == lo:
                depth += 1
            elif ch == hi:
                depth -= 1
            if depth == 0 and idx < len(line) - 1:
                wraps_all = False
                break
        if wraps_all:
            line = inner.strip()
    return line


def _clean_line(text: str | None) -> str:
    """応答の先頭の 1 行から前置き・「見出し:」・全体引用符・末尾句点を除く。"""
    lines = _unwrap_single_value_json(text or "").strip().splitlines()
    line = lines[0].strip() if lines else ""
    line = line.removeprefix("見出し:").removeprefix("見出し：").strip()
    line = _strip_outer_quotes(line.rstrip("。")).rstrip("。")
    return line[:TITLE_JA_MAX]


def _is_valid_ja_title(fixed: str) -> bool:
    return (
        bool(fixed)
        and not fixed.startswith(("{", "["))
        and _has_japanese_kana(fixed)
        and not looks_chinese(fixed)
    )


async def ensure_japanese_title(
    summary: SummaryOutput,
    llm: LLMClient,
    *,
    article_id: str,
    original_title: str = "",
    has_title: bool = True,
    title_llm: LLMClient | None = None,
) -> SummaryOutput:
    """見出しを日本語に整える。

    ``TITLE_TRANSLATE_VIA_N``:
    - ``0`` (既定): 従来の ``TITLE_ZH_RETRY`` 経路 (中国語素通し時のみ ``llm`` で 1 回作り直す)
    - ``retry``: 未翻訳 (中国語・原題そのままの非日本語) 時のみ N 枠 (``ARTICLE_TRANSLATE``)
      ＋参考要約 1 文目で訳し直す
    - ``all``: 非日本語の原題 (``has_title=True``) は常に N 枠＋参考要約 1 文目で訳す
      (翻訳経路を N 枠へ一本化。失敗・空・未翻訳時は ``summary.title_ja`` を維持)
    """
    via_n = _via_n_mode()
    title_ja = (summary.title_ja or "").strip()
    orig = original_title.strip()
    if via_n == "0":
        mode = _mode()
        if mode == "0" or not looks_chinese(title_ja):
            return summary
        _log.info("title_zh_untranslated", article_id=article_id, mode=mode)
        if mode != "1":
            return summary
        target_llm = llm
        prompt = _PROMPT.format(title=title_ja)
        event_prefix = "title_zh_retry"
    elif via_n == "all" and has_title and orig and not _has_japanese_kana(orig):
        source = orig
        ctx = _first_sentence(getattr(summary, "summary", ""))
        prompt = _CTX_PROMPT.format(title=source, ctx=ctx) if ctx else _PROMPT.format(title=source)
        target_llm = title_llm if title_llm is not None else _resolve_n_translator()
        event_prefix = "title_via_n"
    else:
        if not _needs_non_ja_retry(orig, title_ja, has_title=has_title):
            return summary
        source = orig if (has_title and orig and not _has_japanese_kana(orig)) else title_ja
        ctx = _first_sentence(getattr(summary, "summary", ""))
        prompt = _CTX_PROMPT.format(title=source, ctx=ctx) if ctx else _PROMPT.format(title=source)
        target_llm = title_llm if title_llm is not None else _resolve_n_translator()
        event_prefix = "title_via_n_retry"

    from src.tools.provenance import budget_scope, measure_prompt_budget, prompt_scope

    use_title_system = event_prefix.startswith("title_via_n") and _title_system_enabled()
    try:
        with (
            prompt_scope("inline:title_translation"),
            budget_scope(measure_prompt_budget("article_translate", len(prompt))),
            watch_truncation() as probe,
        ):
            if use_title_system:
                resp = await target_llm.generate(
                    prompt,
                    system=TITLE_SYSTEM_PROMPT,
                    temperature=0.0,
                    max_tokens=_MAX_TOKENS,
                    think=False,
                )
            else:
                resp = await target_llm.generate(
                    prompt, temperature=0.0, max_tokens=_MAX_TOKENS, think=False
                )
    except Exception as e:  # noqa: BLE001 — 見出しの作り直しの失敗で要約全体は落とさない
        _log.warning(f"{event_prefix}_failed", article_id=article_id, error=type(e).__name__)
        return summary
    if probe.truncated:
        _log.warning(f"{event_prefix}_capped", article_id=article_id, max_tokens=_MAX_TOKENS)
        return summary
    fixed = _clean_line(resp.text)
    if not _is_valid_ja_title(fixed):
        _log.info(f"{event_prefix}_rejected", article_id=article_id)
        return summary
    _log.info(f"{event_prefix}_applied", article_id=article_id)
    return summary.model_copy(update={"title_ja": fixed})


def title_grounding_policy(
    *,
    article_title: str,
    title_translated: str,
    feed_title: str,
    body_head: str,
    summary_text: str,
    trust_input_title: bool,
    base_fallback_ok: bool,
) -> tuple[str, bool]:
    """和訳見出しの接地検証に使う材料文字列と、失敗時に原題へ戻してよいかを返す。

    中国語記事 (原題が ``looks_chinese``、または原題にかなが無く本文冒頭が ``looks_chinese``)
    では、``微軟``→``Microsoft`` / ``蘋果``→``Apple`` / ``台積電``→``TSMC`` のような正当な
    和訳が中国語原文に無い英字トークンを含む。そのため翻訳済み要約も接地材料に加え、
    和訳見出しがかなを含む日本語である限り中国語原題へは戻さない (英語記事の幻覚ガードは不変)。
    """
    src_is_zh = looks_chinese(article_title) or (
        not _has_japanese_kana(article_title) and looks_chinese(body_head[:400])
    )
    parts = [feed_title]
    if trust_input_title:
        parts.append(article_title)
    parts.append(body_head)
    if src_is_zh and summary_text:
        parts.append(summary_text)
    ja_looks_ok = _has_japanese_kana(title_translated) and not looks_chinese(title_translated)
    fallback_ok = base_fallback_ok and not (src_is_zh and ja_looks_ok)
    return " ".join(parts), fallback_ok


__all__ = [
    "TITLE_SYSTEM_ENV",
    "TITLE_SYSTEM_PROMPT",
    "TITLE_TRANSLATE_VIA_N_ENV",
    "TITLE_ZH_RETRY_ENV",
    "ensure_japanese_title",
    "title_grounding_policy",
]
