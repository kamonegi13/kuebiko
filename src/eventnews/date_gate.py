"""eventnews-v8 の facts・caveats の行の日付 (``date`` / ``date_role``) の関門 (設計 §3.2)。

LLM は呼ばない・純粋関数。違反は (kind, detail) の並びで返す。kind が ``soft:`` で始まるものは
語の照合で誤検出がありうる検査 (§3.2 の 2・3) で、本番では shadow (記録だけ)、教師の組み立てでは
直しの候補として数える (落とす判断は人・Opus の確かめに回す)。

硬い検査:
- ``date_format``: date が ``YYYY-MM-DD`` / ``YYYY-MM`` / ``""`` でない、または role との組が不正
  (date が空なのに role がある / date があるのに role が空)
- ``date_unsupported``: date の月日 (月だけなら月) が出典 [N] の見せた本文に明示されていない。
  本文に相対の語 (yesterday / 昨日 等) があり、date が報道日 (日本時間) の 0〜7 日前なら通す
- ``date_year_implausible``: date の年が本文に無く、報道日の年 (月が報道月より後なら前年) とも違う
- ``date_missing``: text が月日を 1 つだけ述べるのに date が空
- ``text_date_mismatch``: text の月日が date と違う (text の月日のどれとも一致しない)

柔らかい検査 (``soft:``):
- ``soft:date_not_in_text``: date があるのに text が月日も月も述べない (「同日」「翌 25 日」
  「月曜」のように本文の表現で書いた行は正しいので、硬い検査にしない)
- ``soft:date_role_conflict``: 本文で date の前後 40 字に報告の語しか無いのに role が event、
  または予定の語しか無いのに role が plan 以外
- ``soft:text_role_conflict``: role が event なのに text がその日付に公表・発表の述語を付ける、
  または role が report なのに text がその日付に行為の語を付ける
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta, timezone

MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}
_MON = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
_JA_MD = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_JA_M = re.compile(r"(?<!\d)(\d{1,2})\s*月(?!\s*\d{1,2}\s*日|\s*期)")
_EN_MD = re.compile(r"\b" + _MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?\b")
_EN_DM = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MON + r"(?![a-z])")
_EN_M = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|"
    r"November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\b"
)
_ISO = re.compile(r"\b(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})\b")
#: 18/10/2026 (日/月) と 10/18/2026 (月/日)。どちらとも読めるときは両方を数える
_SLASH_Y = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(20\d\d)(?![\d/])")
_YEAR = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d)")
_DATE_VALUE = re.compile(r"^(\d{4})-(\d{2})(?:-(\d{2}))?$")
_RELATIVE = re.compile(
    r"\b(yesterday|today|tonight|this (?:morning|afternoon|evening|week)|last (?:week|night|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)|on (?:monday|tuesday|wednesday|"
    r"thursday|friday|saturday|sunday)|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"earlier this week)\b|昨日|今日|本日|一昨日|先週|今週|[月火水木金土日]曜",
    re.I,
)
#: text 内に解決すべき相対日付があるか (習慣表現「第 2・第 4 水曜日」・一般的な「今日」を除く)
_TEXT_RELATIVE_DATE = re.compile(r"昨日|一昨日|本日|先週|今週|先月|今月|[月火水木金土日]曜")
_HABITUAL_WEEKDAY = re.compile(r"第\s*\d+(?:\s*[・、,]\s*第\s*\d+)*\s*[月火水木金土日]曜")
_REPORT_WORDS = re.compile(
    r"\b(report(?:ed|s)?|announc\w*|disclos\w*|publish\w*|reveal\w*|said|says|statement|"
    r"press release|advisory|blog post|notif\w*)\b|公表|発表|報告|明らかに|声明|公開",
    re.I,
)
_PLAN_WORDS = re.compile(
    r"\b(will|scheduled|plans? to|expected to|set to|due to|upcoming)\b|予定|見込み|見通し", re.I
)
_EVENT_WORDS = re.compile(
    r"\b(attack\w*|breach\w*|arrest\w*|exploit\w*|compromis\w*|hack\w*|launch\w*|detect\w*|"
    r"discover\w*|observ\w*|occur\w*|struck|hit|stole|encrypt\w*|deployed|intrud\w*|"
    r"seiz\w*|outage|disrupt\w*)\b|攻撃|侵入|逮捕|発生|検知|発見|観測|障害|停止|窃取|押収",
    re.I,
)
_TEXT_REPORT_AFTER = re.compile(r"^.{0,15}?(発表|公表|報告|明らかにし|声明を出し)")
_TEXT_ACT_AFTER = re.compile(r"^.{0,15}?(攻撃|侵入|使用|作戦|発生|悪用)")
_ROLE_WINDOW = 40
_RELATIVE_MAX_DAYS = 7
#: 本文の明示の日付からの相対 (the next day / 翌日 / the day before / 前日): 明示の日付 ±1 日を通す
_ADJACENT_DAY = re.compile(
    r"\b(?:the )?(?:next|following) day\b|\ba day (?:later|earlier)\b|\bthe day (?:before|after)\b"
    r"|翌日|前日",
    re.I,
)
_JST = timezone(timedelta(hours=9))


def _nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


def month_days(text: str) -> set[tuple[int, int]]:
    """本文・text が明示する (月, 日) の組 (日本語・英語の月名・ISO)。"""
    t = _nfkc(text)
    out = {(int(m), int(d)) for m, d in _JA_MD.findall(t)}
    out |= {(int(m), int(d)) for _, m, d in _ISO.findall(t)}
    out |= {(MONTHS[m[:3].lower()], int(d)) for m, d in _EN_MD.findall(t)}
    out |= {(MONTHS[m[:3].lower()], int(d)) for d, m in _EN_DM.findall(t)}
    for a, b, _ in _SLASH_Y.findall(t):
        out |= {(int(b), int(a)), (int(a), int(b))}
    return {x for x in out if 1 <= x[0] <= 12 and 1 <= x[1] <= 31}


def months(text: str) -> set[int]:
    """本文・text が明示する月 (月日の月も含む)。"""
    t = _nfkc(text)
    out = {m for m, _ in month_days(t)}
    out |= {int(m) for m in _JA_M.findall(t)}
    out |= {MONTHS[m[:3].lower()] for m in _EN_M.findall(t)}
    return {m for m in out if 1 <= m <= 12}


def _parse_ts(ts: str) -> date | None:
    try:
        dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(_JST).date()


def _format_issue(value: str, role: str) -> bool:
    if not value:
        return role != ""
    return _DATE_VALUE.match(value) is None or role == ""


def _relative_ok(body: str, day: date | None, ts: date | None) -> bool:
    if day is None or ts is None or not _RELATIVE.search(body):
        return False
    return timedelta(0) <= ts - day <= timedelta(days=_RELATIVE_MAX_DAYS)


def _adjacent_ok(body: str, day: date | None, year: int) -> bool:
    """本文に「翌日・前日」の語があり、date が本文の明示の月日の ±1 日なら通す。"""
    if day is None or not _ADJACENT_DAY.search(_nfkc(body)):
        return False
    for m, d in month_days(body):
        try:
            explicit = date(year, m, d)
        except ValueError:
            continue
        if abs((day - explicit).days) == 1:
            return True
    return False


def _year_ok(year: int, month: int, body: str, ts: date | None) -> bool:
    if str(year) in set(_YEAR.findall(_nfkc(body))):
        return True
    if ts is None:
        return True
    expected = ts.year - 1 if month > ts.month else ts.year
    return year in (expected, ts.year)


def _body_windows(body: str, month: int, day: int | None) -> list[str]:
    """本文で date の月日 (月だけなら月) が出る箇所の前後 ``_ROLE_WINDOW`` 字。"""
    t = _nfkc(body)
    out: list[str] = []
    patterns = [_JA_MD, _EN_MD, _EN_DM, _ISO] if day is not None else [_JA_M, _EN_M]
    for pat in patterns:
        for m in pat.finditer(t):
            if _match_is(m, pat, month, day):
                out.append(t[max(0, m.start() - _ROLE_WINDOW) : m.end() + _ROLE_WINDOW])
    return out


def _match_is(m: re.Match[str], pat: re.Pattern[str], month: int, day: int | None) -> bool:
    g = m.groups()
    if pat is _JA_MD:
        return (int(g[0]), int(g[1])) == (month, day)
    if pat is _ISO:
        return (int(g[1]), int(g[2])) == (month, day)
    if pat is _EN_MD:
        return (MONTHS[g[0][:3].lower()], int(g[1])) == (month, day)
    if pat is _EN_DM:
        return (MONTHS[g[1][:3].lower()], int(g[0])) == (month, day)
    if pat is _JA_M:
        return int(g[0]) == month
    return MONTHS[g[0][:3].lower()] == month


def _role_conflict(windows: list[str], role: str) -> str:
    if not windows:
        return ""
    joined = " ".join(windows)
    has_report = bool(_REPORT_WORDS.search(joined))
    has_plan = bool(_PLAN_WORDS.search(joined))
    has_event = bool(_EVENT_WORDS.search(joined))
    if role == "event" and has_report and not has_event and not has_plan:
        return "report_only_context"
    if role != "plan" and has_plan and not has_event and not has_report:
        return "plan_only_context"
    return ""


def _text_role_conflict(text: str, month: int, day: int | None, role: str) -> str:
    t = _nfkc(text)
    for m in _JA_MD.finditer(t) if day is not None else _JA_M.finditer(t):
        if not _match_is(m, _JA_MD if day is not None else _JA_M, month, day):
            continue
        tail = t[m.end() :]
        if role == "event" and _TEXT_REPORT_AFTER.match(tail):
            return "event_date_with_report_predicate"
        if role == "report" and _TEXT_ACT_AFTER.match(tail):
            return "report_date_with_act_predicate"
    return ""


def date_findings(
    text: str,
    value: str,
    role: str,
    source_index: int,
    texts: Mapping[int, str],
    report_ts: Mapping[int, str],
) -> list[tuple[str, str]]:
    """1 行の日付の違反 (kind, detail)。``report_ts`` = [N] → 記事の時刻 (ISO)。"""
    text_md = month_days(text)
    if _format_issue(value, role):
        return [("date_format", "")]
    if not value:
        if len(text_md) == 1:
            return [("date_missing", "")]
        if text_md:
            return []
        scrubbed = _HABITUAL_WEEKDAY.sub("", _nfkc(text))
        if _TEXT_RELATIVE_DATE.search(scrubbed):
            return [("soft:date_missing_relative", "")]
        if len(months(text)) == 1:
            return [("soft:date_missing_month", "")]
        return []
    body = texts.get(source_index, "") if source_index else "\n".join(texts.values())
    ts = _parse_ts(report_ts.get(source_index, "")) if source_index else None
    m = _DATE_VALUE.match(value)
    assert m is not None
    year, month = int(m.group(1)), int(m.group(2))
    day = int(m.group(3)) if m.group(3) else None
    out: list[tuple[str, str]] = []
    try:
        as_day = date(year, month, day) if day else None
    except ValueError:
        return [("date_format", "invalid_calendar_date")]
    if day is not None:
        supported = (
            (month, day) in month_days(body)
            or _relative_ok(body, as_day, ts)
            or _adjacent_ok(body, as_day, year)
        )
    else:
        supported = month in months(body)
    if not supported:
        out.append(("date_unsupported", ""))
    elif not _year_ok(year, month, body, ts):
        out.append(("date_year_implausible", ""))
    mismatch = (month, day) not in text_md if day is not None else month not in months(text)
    if text_md and mismatch:
        out.append(("text_date_mismatch", ""))
    elif not text_md and month not in months(text):
        out.append(("soft:date_not_in_text", ""))
    soft = _role_conflict(_body_windows(body, month, day), role)
    if soft:
        out.append(("soft:date_role_conflict", soft))
    soft_text = _text_role_conflict(text, month, day, role)
    if soft_text:
        out.append(("soft:text_role_conflict", soft_text))
    return out
