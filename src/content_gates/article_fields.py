"""記事要約フィールドの決定論内容関門 (CT-12 / CT-09)。"""

from __future__ import annotations

import re
from datetime import date, timedelta

from src.content_gates.spec import CheckHit, CheckSpec
from src.pipeline.denied_body_grounding import is_date_grounded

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

# CT-09: 7 曜日の語 (日英) と相対日表現
_RELATIVE_DAY_RE = re.compile(r"今日|昨日|\b(?:today|yesterday)\b", re.IGNORECASE)
_WEEKDAY_PATTERNS: tuple[tuple[int, re.Pattern[str]], ...] = (
    (0, re.compile(r"月曜日?|\bmonday\b", re.IGNORECASE)),
    (1, re.compile(r"火曜日?|\btuesday\b", re.IGNORECASE)),
    (2, re.compile(r"水曜日?|\bwednesday\b", re.IGNORECASE)),
    (3, re.compile(r"木曜日?|\bthursday\b", re.IGNORECASE)),
    (4, re.compile(r"金曜日?|\bfriday\b", re.IGNORECASE)),
    (5, re.compile(r"土曜日?|\bsaturday\b", re.IGNORECASE)),
    (6, re.compile(r"日曜日?|\bsunday\b", re.IGNORECASE)),
)
_WEEKDAY_LABELS: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

SPEC_EVENT_WEEKDAY = CheckSpec(
    name="summary_event_weekday",
    product="article_summary",
    fields=("event_date",),
    failure="wrong_number",
    compares="日付の曜日と、本文に書かれた曜日",
    action="correct",
    mode_env="SUMMARY_EVENT_DATE_CHECK",
    where="src.pipeline.briefing:_build_briefing",
    checker="src.content_gates.article_fields:event_weekday_hits",
    lexical="曜日の語は 7 個 × 日英 — 曜日名は固定の閉じた集合",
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


def event_weekday_hits(
    event_date: str,
    precision: str,
    body: str,
    published: date,
) -> list[CheckHit]:
    """本文の曜日と食い違う発生日を検出し、曜日が 1 種類なら公開日以前の最近日を after に入れる。"""
    if precision != "day" or not event_date or not body:
        return []
    try:
        saved = date.fromisoformat(event_date.strip())
    except ValueError:
        return []
    if is_date_grounded(event_date, body):
        return []
    if _RELATIVE_DAY_RE.search(body):
        return []
    found = [wd for wd, pat in _WEEKDAY_PATTERNS if pat.search(body)]
    if not found or saved.weekday() in found:
        return []
    after: str | None = None
    if len(found) == 1:
        delta = (published.weekday() - found[0]) % 7
        after = (published - timedelta(days=delta)).isoformat()
    body_wds = ",".join(_WEEKDAY_LABELS[w] for w in found)
    return [
        CheckHit(
            field_name="event_date",
            rule="weekday_mismatch",
            before=event_date,
            after=after,
            detail=f"saved={_WEEKDAY_LABELS[saved.weekday()]} body={body_wds}",
        )
    ]
