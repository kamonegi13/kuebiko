"""事象ニュースの事実行 speaker 欄の決定論確認 (IN-17 / V22、旗 EVENTNEWS_SPEAKER_COLUMN)。

規則 (docs/design/coherence_1227/02_detail/inducement.md#IN-17):
1. ``speaker`` は「記事」か、出典記事に現れる名前 (空も可)。
2. ``speaker`` が「記事」以外で、その文字列が出典記事に無ければ空文字列にする。**行は落とさない**。
3. 表示は変えない。``speaker`` が「記事」なのに文が「〇〇は〜と述べた」の形なら影に記録する。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import structlog

from src.eventnews.v8_rows import FactRowV8Speaker

_log = structlog.get_logger(__name__)

ARTICLE_SPEAKER = "記事"
_ARTICLE_SPEAKER_ALIASES = frozenset({ARTICLE_SPEAKER, "[記事]"})

_FACTS_LINE_TARGET = '"date_role": "event / report / plan (date が空なら空文字)"}'
_FACTS_LINE_SPEAKER = (
    '"date_role": "event / report / plan (date が空なら空文字)", '
    '"speaker": "anchor に書かれた発言者名 (記事自身なら 記事、言えないときは 記事 または空文字)"}'
)
_RULE_ANCHOR = (
    '- **subject**: anchor と同じ箇所で言う・する・受ける主体の原文表記 / 記事自身は `"[記事]"` / '
    '主体なしは `""`。text の主語と一致させる。'
)
_RULE_SPEAKER = (
    _RULE_ANCHOR
    + '\n- **speaker**: 事実の行の発言者。値は `"記事"` か `anchor` の中に書かれた名前。'
    '言えないときは `"記事"` (空文字も可)。記事の筆者や第三者の発言を当事者の発言にしない。'
)


def apply_speaker_prompt(prompt: str) -> str:
    """render 済み v9-slim プロンプトへ IN-17 の speaker 欄とルールを足す (旗 1 のみ)。"""
    out = prompt.replace(_FACTS_LINE_TARGET, _FACTS_LINE_SPEAKER, 1)
    return out.replace(_RULE_ANCHOR, _RULE_SPEAKER, 1)


# 「〇〇は〜と述べた/発表した/主張した/...」のような発言帰属表現
_SPEECH_ATTRIBUTION_RE = re.compile(
    r"[^、。]{1,40}?\s*は[^。]{0,60}"
    r"(?:と述べた|と発表した|と説明した|と主張した|と明らかにした"
    r"|と報告した|と指摘した|と警告した|と語った|としている|と表明した)"
)


@dataclass(frozen=True)
class SpeakerCheckResult:
    """speaker 決定論確認の結果 (行数は入力と常に同一)。"""

    rows: tuple[FactRowV8Speaker, ...]
    blanked_count: int
    mismatch_count: int


def _speaker_in_source(speaker: str, source_text: str) -> bool:
    if not source_text:
        return False
    return speaker.casefold() in source_text.casefold()


def validate_speaker_rows(
    rows: Sequence[FactRowV8Speaker],
    source_texts: Mapping[int, str],
    *,
    log_shadow: bool = True,
) -> SpeakerCheckResult:
    """speaker 欄を検査・正規化する。出典に無い speaker は空にし、行は一切落とさない。"""
    cleaned: list[FactRowV8Speaker] = []
    blanked = 0
    mismatches = 0

    for row in rows:
        raw_speaker = row.speaker.strip()
        if not raw_speaker:
            normalized = ""
        elif raw_speaker in _ARTICLE_SPEAKER_ALIASES:
            normalized = ARTICLE_SPEAKER
        else:
            src = source_texts.get(row.source_index, "")
            if _speaker_in_source(raw_speaker, src):
                normalized = raw_speaker
            else:
                normalized = ""
                blanked += 1

        if normalized == ARTICLE_SPEAKER and _SPEECH_ATTRIBUTION_RE.search(row.text):
            mismatches += 1

        cleaned.append(row.model_copy(update={"speaker": normalized}))

    if log_shadow and (blanked or mismatches):
        _log.info(
            "eventnews_speaker_check",
            total_facts=len(cleaned),
            blanked_count=blanked,
            article_speech_mismatch=mismatches,
        )
    if log_shadow and mismatches:
        _log.info(
            "eventnews_speaker_attribution_mismatch",
            total_facts=len(cleaned),
            mismatch_count=mismatches,
        )

    return SpeakerCheckResult(
        rows=tuple(cleaned),
        blanked_count=blanked,
        mismatch_count=mismatches,
    )
