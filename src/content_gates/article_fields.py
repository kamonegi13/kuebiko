"""記事要約フィールドの決定論内容関門 (CT-12 / CT-09)。"""

from __future__ import annotations

import re

from src.content_gates.spec import CheckHit, CheckSpec

# CT-12: 2 字以上の語が 3 回以上連続する反復ループ。
# 先頭は数字・記号・空白・アンダースコア以外 (数字列 "000000" は除外)。
_LOOP = re.compile(r"([^\W\d_][^\s。、]{1,19}?)\1{2,}")

# CT-12: 括弧内の「本文に記述がない・省略した」型のモデル独り言。
_OMISSION = re.compile(
    r"[（(][^（）()]{0,60}(?:本文|原文|記事)に(?:は)?[^（）()]{0,30}"
    r"(?:記述|記載|言及)(?:が|は)?(?:無|な)[^（）()]{0,30}[)）]"
    r"|[（(][^（）()]{0,60}(?:要約|本要約)(?:では|から|には)[^（）()]{0,30}"
    r"(?:省略|割愛|含め(?:ない|ていない))[^（）()]{0,20}[)）]"
)

SPEC_TITLE_LOOP = CheckSpec(
    name="summary_title_loop",
    product="article_summary",
    fields=("title_ja",),
    failure="repetition",
    compares="見出しの中の同じ語の 3 連続",
    action="fallback",
    mode_env=None,
    where="src.pipeline.briefing:_build_briefing",
    checker="src.content_gates.article_fields:fallback_looped_title",
)

SPEC_OMISSION_REMARK = CheckSpec(
    name="summary_omission_remark",
    product="article_summary",
    fields=("summary", "analyst_note"),
    failure="format",
    compares="括弧内の「本文に記述がない・省略した」",
    action="drop",
    mode_env=None,
    where="src.pipeline.briefing:_build_briefing",
    checker="src.content_gates.article_fields:check_omission_remarks",
    lexical="括弧 + 「本文・要約」 + 「無い・省略」— モデルが自分の作業を述べる文型だけ",
)


def looped_unit(title: str) -> str:
    """2 字以上の語が 3 回以上続くとき、その語。1 種類の文字だけの語 (ハハハ) は対象外。"""
    return next(
        (m.group(1) for m in _LOOP.finditer(title) if len(set(m.group(1))) >= 2),
        "",
    )


def _collapse_loops(text: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        unit = m.group(1)
        return unit if len(set(unit)) >= 2 else m.group(0)

    return _LOOP.sub(_repl, text)


def fallback_looped_title(title: str, original_title: str) -> tuple[str, list[CheckHit]]:
    """反復ループの見出しを原題に戻す (原題が空か反復するなら最初の 1 回だけ残す)。"""
    unit = looped_unit(title)
    if not unit:
        return title, []
    if original_title.strip() and not looped_unit(original_title):
        fixed = original_title
        rule = "title_loop_fallback_original"
    else:
        fixed = _collapse_loops(title).strip() or title
        rule = "title_loop_collapse"
    hit = CheckHit(
        field_name="title_ja",
        rule=rule,
        before=title,
        after=fixed,
        detail=f"unit_len={len(unit)}",
    )
    return fixed, [hit]


def strip_omission_remarks(text: str) -> str:
    """括弧内の「本文に記述がない・省略した」を削る。空になるなら元のまま残す。"""
    if not text or not _OMISSION.search(text):
        return text
    cleaned = _OMISSION.sub("", text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    return cleaned if cleaned else text


def check_omission_remarks(
    text: str,
    *,
    field_name: str = "summary",
) -> tuple[str, list[CheckHit]]:
    """独り言の括弧を検査して除去し、当たり一覧を返す。"""
    matches = list(_OMISSION.finditer(text))
    if not matches:
        return text, []
    after = strip_omission_remarks(text)
    if after == text:
        return text, []
    hit = CheckHit(
        field_name=field_name,
        rule="omission_remark",
        before=text,
        after=after,
        detail=f"removed={len(matches)}",
    )
    return after, [hit]
