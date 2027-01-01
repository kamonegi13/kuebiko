"""事象発生日 (event_date) の年欠落決定論解決 (Phase 2 Commit 1)。

記事本文に年号なしの月日/祝日表記しかなく、LLM の学習時 prior により年が 1〜2 年ズレた
(過去方向・年始の未来方向双方) 場合に、公開日 (JST) と本文接地・他年/回顧語/曜日ガードに
基づいて決定論で年を補正する。1 つでも安全条件を欠く場合は無変更で返す (フェイルセーフ)。
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))

#: 公開日として信用できる由来 (DB ``articles.published_at_source`` / ``Article.published_source``)。
TRUSTED_PUBLISHED_SOURCES: frozenset[str] = frozenset({"feed", "post"})

_ISO_DAY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")

_EN_MONTH_PATTERNS: dict[int, str] = {
    1: r"(?:january|jan)",
    2: r"(?:february|feb)",
    3: r"(?:march|mar)",
    4: r"(?:april|apr)",
    5: r"(?:may)",
    6: r"(?:june|jun)",
    7: r"(?:july|jul)",
    8: r"(?:august|aug)",
    9: r"(?:september|sept|sep)",
    10: r"(?:october|oct)",
    11: r"(?:november|nov)",
    12: r"(?:december|dec)",
}

_HOLIDAY_PATTERNS: dict[tuple[int, int], tuple[str, str]] = {
    (12, 24): (r"christmas\s+eve", r"クリスマスイブ"),
    (12, 25): (r"christmas\s+day", r"クリスマス当日"),
    (12, 31): (r"new\s+year['’]?s\s+eve", r"大晦日"),
}

# マスク対象 (同一長の空白へ置換してオフセットを保存)
_NON_DATE_YEAR_MASK_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"CVE-\d{4}-\d{4,}", re.IGNORECASE),
    re.compile(r"https?://\S+", re.IGNORECASE),
    re.compile(r"(?:©|\(c\)|copyright)\s*(?:\d{4}\s*[-–]\s*)?\d{4}", re.IGNORECASE),
)

_RETRO_JA_LAST_YEAR_RE = re.compile(r"(?:昨年|前年|去年)")
_RETRO_OTHER_RE = re.compile(
    r"(?:一昨年|1年前|2年前|last\s+year|a\s+year\s+ago|one\s+year\s+ago"
    r"|a\s+year\s+earlier|previous\s+year|prior\s+year)",
    re.IGNORECASE,
)

_WEEKDAY_PATTERNS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"(?:\bmonday\b|月曜日?|\(月\))", re.IGNORECASE), 0),
    (re.compile(r"(?:\btuesday\b|火曜日?|\(火\))", re.IGNORECASE), 1),
    (re.compile(r"(?:\bwednesday\b|水曜日?|\(水\))", re.IGNORECASE), 2),
    (re.compile(r"(?:\bthursday\b|木曜日?|\(木\))", re.IGNORECASE), 3),
    (re.compile(r"(?:\bfriday\b|金曜日?|\(金\))", re.IGNORECASE), 4),
    (re.compile(r"(?:\bsaturday\b|土曜日?|\(土\))", re.IGNORECASE), 5),
    (re.compile(r"(?:\bsunday\b|日曜日?|\(日\))", re.IGNORECASE), 6),
)

_ERA_BASE: dict[str, int] = {"令和": 2018, "平成": 1988, "昭和": 1925}
_KANJI_DIGITS: dict[str, int] = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

_SENTENCE_SPLIT_RE = re.compile(
    r"(?:\n|[。！？]|(?<!\b(?:Jan|Feb|Mar|Apr|Aug|Sep|Oct|Nov|Dec))\.\s+)", re.IGNORECASE
)


def _clipped_window(text: str, start: int, end: int, radius: int) -> str:
    """(start, end) の前後 radius 文字を切り出すが、文・段落境界を越えない。"""
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    left_chunk = text[lo:start]
    right_chunk = text[end:hi]
    left_splits = list(_SENTENCE_SPLIT_RE.finditer(left_chunk))
    if left_splits:
        lo += left_splits[-1].end()
    right_split = _SENTENCE_SPLIT_RE.search(right_chunk)
    if right_split:
        hi = end + right_split.start()
    return text[lo:hi]


def _parse_era_num(token: str) -> int | None:
    if token == "元":
        return 1
    if token.isdigit():
        return int(token)
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _KANJI_DIGITS.get(left, 1) if left else 1
        ones = _KANJI_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    if len(token) == 1 and token in _KANJI_DIGITS:
        return _KANJI_DIGITS[token]
    return None


def _mask_non_date_years(norm_body: str) -> str:
    """CVE・URL・コピーライト内の 4 桁年を同一長空白でマスクしオフセットを保持する。"""
    out = norm_body
    for pat in _NON_DATE_YEAR_MASK_RES:
        out = pat.sub(lambda m: " " * len(m.group(0)), out)
    return out


def _has_explicit_other_year_for_md(
    clean_body: str,
    month: int,
    day: int,
    cand_year: int,
) -> bool:
    """(month, day) に候補年以外の明示年が結合した完全日付表記が本文にあるか (R1)。"""
    mp = _EN_MONTH_PATTERNS[month]
    # 1-5: 4 桁西暦の完全日付表記
    year_patterns: list[re.Pattern[str]] = [
        re.compile(rf"(?<!\d)((?:19|20)\d{{2}})[/-]0?{month}[/-]0?{day}(?!\d)"),
        re.compile(rf"(?<!\d)((?:19|20)\d{{2}})\s*年\s*0?{month}\s*月\s*0?{day}\s*日(?!\d)"),
        re.compile(rf"(?<!\d)0?{month}[/-]0?{day}[/-]((?:19|20)\d{{2}})(?!\d)"),
        re.compile(rf"(?<!\d)0?{day}[/-]0?{month}[/-]((?:19|20)\d{{2}})(?!\d)"),
        re.compile(
            rf"\b{mp}\.?\s+{day}(?:st|nd|rd|th)?(?:\s*,\s*|\s+)((?:19|20)\d{{2}})(?!\d)",
            re.IGNORECASE,
        ),
        re.compile(
            rf"(?<!\d){day}(?:st|nd|rd|th)?\s+(?:of\s+)?{mp}\.?(?:\s*,\s*|\s+)((?:19|20)\d{{2}})(?!\d)",
            re.IGNORECASE,
        ),
    ]
    holiday = _HOLIDAY_PATTERNS.get((month, day))
    if holiday is not None:
        en_h, ja_h = holiday
        year_patterns.append(
            re.compile(rf"\b(?:{en_h})\s*,?\s*((?:19|20)\d{{2}})(?!\d)", re.IGNORECASE)
        )
        year_patterns.append(re.compile(rf"(?<!\d)((?:19|20)\d{{2}})\s*年?\s*(?:の)?(?:{ja_h})"))
    for pat in year_patterns:
        for m in pat.finditer(clean_body):
            if int(m.group(1)) != cand_year:
                return True

    # 6: 短縮年 ('25年12月24日)
    short_pat = re.compile(rf"'(\d{{2}})\s*年\s*0?{month}\s*月\s*0?{day}\s*日(?!\d)")
    for m in short_pat.finditer(clean_body):
        yy = int(m.group(1))
        yr = (1900 + yy) if yy >= 70 else (2000 + yy)
        if yr != cand_year:
            return True

    # 7: 和暦結合 (令和7年12月24日 / 令和七年12月24日)
    era_pat = re.compile(
        rf"(令和|平成|昭和)\s*(\d+|[一二三四五六七八九十元]+)\s*年\s*0?{month}\s*月\s*0?{day}\s*日(?!\d)"
    )
    for m in era_pat.finditer(clean_body):
        num = _parse_era_num(m.group(2))
        if num is None or _ERA_BASE[m.group(1)] + num != cand_year:
            return True

    return False


def _find_md_matches(clean_body: str, month: int, day: int) -> list[tuple[int, int]]:
    """年号なしの (month, day) / 祝日スパンを厳密な左右数字境界で収集する。"""
    mp = _EN_MONTH_PATTERNS[month]
    pats: list[re.Pattern[str]] = [
        re.compile(rf"(?<!\d)0?{month}\s*月\s*0?{day}\s*日(?!\d)"),
        re.compile(rf"\b{mp}\.?\s+{day}(?:st|nd|rd|th)?\b(?!\d)", re.IGNORECASE),
        re.compile(rf"(?<!\d){day}(?:st|nd|rd|th)?\s+(?:of\s+)?{mp}\b", re.IGNORECASE),
        re.compile(rf"(?<![\d/-])0?{month}[/-]0?{day}(?![\d/-])"),
    ]
    holiday = _HOLIDAY_PATTERNS.get((month, day))
    if holiday is not None:
        en_h, ja_h = holiday
        pats.append(re.compile(rf"\b{en_h}\b", re.IGNORECASE))
        pats.append(re.compile(ja_h))
    spans: list[tuple[int, int]] = []
    for pat in pats:
        for m in pat.finditer(clean_body):
            spans.append((m.start(), m.end()))
    return spans


def _window_has_other_date_year(win: str, cand_year: int) -> bool:
    """近傍ウィンドウ内に候補年以外の年が日付文脈で含まれるか。"""
    for pat in (
        re.compile(r"(?<!\d)((?:19|20)\d{2})\s*[年/-]"),
        re.compile(r",\s*((?:19|20)\d{2})(?!\d)"),
    ):
        for m in pat.finditer(win):
            if int(m.group(1)) != cand_year:
                return True
    for m in re.finditer(r"'(\d{2})\s*年", win):
        yy = int(m.group(1))
        yr = (1900 + yy) if yy >= 70 else (2000 + yy)
        if yr != cand_year:
            return True
    for m in re.finditer(r"(令和|平成|昭和)\s*(\d+|[一二三四五六七八九十元]+)\s*年", win):
        num = _parse_era_num(m.group(2))
        if num is None or _ERA_BASE[m.group(1)] + num != cand_year:
            return True
    return False


def _window_has_blocking_retro(
    win: str,
    *,
    month: int,
    ref_date: date,
    cand_year: int,
) -> bool:
    """近傍に回顧語があるか (1 月公開 + 昨年 + 12 月で cand_year == ref_date.year - 1 は除外)。"""
    mp = _EN_MONTH_PATTERNS[month]
    if _RETRO_OTHER_RE.search(win):
        return True
    is_jan_dec_last_year = ref_date.month == 1 and month == 12 and cand_year == ref_date.year - 1
    if re.search(rf"\blast\s+{mp}\b", win, re.IGNORECASE) and not is_jan_dec_last_year:
        return True
    return bool(_RETRO_JA_LAST_YEAR_RE.search(win) and not is_jan_dec_last_year)


def _window_has_weekday_conflict(win: str, cand: date) -> bool:
    """近傍に明示曜日があり cand.weekday() と不一致なら True (S2: 安全側に無変更)。"""
    return any(pat.search(win) and wd != cand.weekday() for pat, wd in _WEEKDAY_PATTERNS)


def resolve_missing_year_event_date(
    event_date: str | None,
    precision: str,
    *,
    body: str,
    published_at: datetime | None,
    published_source: str,
    published_is_placeholder: bool = False,
) -> tuple[str | None, bool]:
    """本文に年号なしの月日/祝日があり、LLM が年を誤補完した場合に決定論で補正する。

    Returns:
        ``(resolved_event_date, was_corrected)``。安全条件を 1 つでも満たさない場合は
        ``(event_date, False)`` を返す。
    """
    if (
        not event_date
        or not isinstance(event_date, str)
        or precision != "day"
        or not body
        or published_at is None
        or published_at.tzinfo is None
        or published_is_placeholder
        or (published_source or "").strip().lower() not in TRUSTED_PUBLISHED_SOURCES
    ):
        return event_date, False

    m = _ISO_DAY_RE.match(event_date.strip())
    if not m:
        return event_date, False
    try:
        parsed = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return event_date, False

    ref_date = published_at.astimezone(JST).date()
    max_date = ref_date + timedelta(days=1)

    try:
        cand = date(max_date.year, parsed.month, parsed.day)
    except ValueError:
        return event_date, False
    if cand > max_date:
        try:
            cand = date(max_date.year - 1, parsed.month, parsed.day)
        except ValueError:
            return event_date, False

    if cand == parsed or not (1 <= abs(cand.year - parsed.year) <= 2):
        return event_date, False

    norm_body = unicodedata.normalize("NFKC", body)
    clean_body = _mask_non_date_years(norm_body)

    # R1: 本文全体に他年結合の完全日付が 1 件でもあれば保護 (無変更)
    if _has_explicit_other_year_for_md(clean_body, parsed.month, parsed.day, cand.year):
        return event_date, False

    spans = _find_md_matches(clean_body, parsed.month, parsed.day)
    if not spans:
        return event_date, False

    valid_found = False
    for s, e in spans:
        wd_win = _clipped_window(clean_body, s, e, 25)
        if _window_has_weekday_conflict(wd_win, cand):
            return event_date, False
        yr_win = _clipped_window(clean_body, s, e, 40)
        if _window_has_other_date_year(yr_win, cand.year):
            continue
        retro_win = _clipped_window(clean_body, s, e, 35)
        if _window_has_blocking_retro(
            retro_win, month=parsed.month, ref_date=ref_date, cand_year=cand.year
        ):
            continue
        valid_found = True

    if not valid_found:
        return event_date, False
    return cand.isoformat(), True


__all__ = [
    "JST",
    "TRUSTED_PUBLISHED_SOURCES",
    "resolve_missing_year_event_date",
]
