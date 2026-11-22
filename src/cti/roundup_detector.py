"""まとめ記事 (複数の独立した事案を束ねた記事) の確定的な判定 (2026-10-18, U2)。

背景: 保存の article_type は要約 LLM の出力そのもので、'recap' の適合率が約 5 割
(単一事案の続報・年次レポートに多く付く)。一方 detect_article_type の正規表現は
「まとめ」単独・Top N で単一事案を拾い (「…についてまとめてみた」)、週刊/週報/週次を拾わない。
ここでは **見出しの定期刊行の語** と **LLM の recap 判定 + 単一事案の手がかり** で判定する。

- 見出しに定期刊行の語 (週刊/週報/Weekly/Newsletter/Digest/Issue # 等) → まとめ記事
- 単一事案の手がかり (まとめてみた / 第N報 / 続報 / 最終報 / 調査結果 等) → 見出しの語が
  無い限りまとめ記事にしない
- LLM が recap と判定し、単一事案の手がかりも侵害カテゴリでもない → まとめ記事

評価は data/eval/U2_roundup_fix_report.md。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from src.eventnews.models import ROUNDUP_KIND
from src.tools.discord_publisher import Importance

#: 見出しの定期刊行・束ねを示す語。単独で「複数の独立した話題の束」と読める。
#: 2026-11-22 改訂 (誤検出の除去、U2 の正解 200 件で適合 24/25 → 24/24・回収は不変):
#: - 「第N回」は単独で使わない (会議「第2回作業部会」「第5回総会」・連載ブログ「Okta Blog 第21回」に
#:   当たり、地政学の記事が状況総括・台帳の根拠から外れていた)。月次のまとめの連載は
#:   「YYYY年M月の情報漏えい」等の月次の語で拾う
#: - weekly / monthly の直後が downloads・users・output 等、および「Washington Monthly」は除く
#: - this week は題の先頭か「this week in / this week's」だけ (文中の「… this week」は普通の記事)
#: - 「ニュースレター・メルマガを停止」(侵害の記事) を除く
_PERIODICAL_TITLE = re.compile(
    r"(週刊|週報|週次|月報(?!告)|日次まとめ|(?<!ゴルフ)ダイジェスト|"
    r"ニュースレター(?![・･]?メルマガ|.{0,6}停止)|先週注目|今週の|今月の|週間.*まとめ|"
    r"回顧|\d{4}\s*年\s*\d{1,2}\s*月の(情報漏えい|情報漏洩|脅威|動向)|"
    r"\b(weekly(?!\s+(downloads?|users?|visits?|installs?|active))|"
    r"(?<!washington\s)monthly(?!\s+(downloads?|users?|visits?|installs?|active|output|subscribers?))|"
    r"roundup|round-up|recap|wrap[- ]?up|newsletter|(?<!golf\s)digest|"
    r"week\s+in\s+review|bulletins?|threatsday)\b|"
    r"^\W*this\s+week\b|\bthis\s+week\s+in\b|\bthis\s+week's\b|"
    r"\bissue\s*#?\s*\d+)",
    re.IGNORECASE,
)

#: 単一事案の経緯・続報を示す手がかり (「まとめ」の語に引きずられない)。
_SINGLE_INCIDENT_CUE = re.compile(
    r"(まとめてみた|第\s*[0-9一二三四五六七八九十]+\s*報|続報|最終報|調査結果|調査完了|"
    r"お詫び|について.{0,10}まとめ)",
)

#: LLM の recap 判定を単独では信用しないカテゴリ (単一の侵害事案の続報・単一の制度解説に多く付く)。
_LLM_UNTRUSTED_CATEGORIES = frozenset({"breach", "policy"})


#: 期間を持つレポートの見出しの語 (月次の脅威動向など)。
_REPORT_WORD = re.compile(
    r"(レポート|動向|トレンド|月報|月次|統計|白書|\breports?\b|\btrends?\b|\bthreat\s+landscape\b|\bmonthly\b)",
    re.IGNORECASE,
)
_PERIOD_JA = re.compile(r"(20\d{2})\s*年\s*(1[0-2]|0?[1-9])\s*月")
_PERIOD_ISO = re.compile(r"\b(20\d{2})[-/](0[1-9]|1[0-2])\b")
_MONTHS = [
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
]  # fmt: skip
_PERIOD_EN = re.compile(r"\b(" + "|".join(_MONTHS) + r")\s+(20\d{2})\b", re.IGNORECASE)


def report_period(title: str) -> str | None:
    """期間つきレポート (月次の脅威動向等) の見出しなら ``YYYY-MM`` を返す (違えば None)。

    統合で「月だけが違う同じ種類のレポート」を結ばないための鍵 (2026-10-22)。期間の表記と
    レポートの語の**両方**がある見出しだけを対象にする (日付を含むだけの事案の見出しは None)。
    """
    text = (title or "").strip()
    if not text or not _REPORT_WORD.search(text):
        return None
    if m := _PERIOD_JA.search(text):
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    if m := _PERIOD_ISO.search(text):
        return f"{m.group(1)}-{m.group(2)}"
    if m := _PERIOD_EN.search(text):
        return f"{m.group(2)}-{_MONTHS.index(m.group(1).lower()) + 1:02d}"
    return None


BASIS_TITLE = "title"
BASIS_LLM = "llm"


def roundup_basis(
    title: str,
    *,
    llm_article_type: str | None = None,
    category: str | None = None,
) -> str | None:
    """まとめ記事と判定した根拠を返す (判定しなければ None)。

    - ``"title"``: 見出しの定期刊行の語 (200 件の正解で適合率 96%)
    - ``"llm"``: LLM の recap 判定 + 単一事案の手がかり・侵害/政策カテゴリでない
      (適合率は 4〜5 割。単一事案の年次レポート・続報を拾う)
    """
    text = (title or "").strip()
    if _PERIODICAL_TITLE.search(text):
        return BASIS_TITLE
    if _SINGLE_INCIDENT_CUE.search(text):
        return None
    if (llm_article_type or "").strip().lower() != "recap":
        return None
    if (category or "") in _LLM_UNTRUSTED_CATEGORIES:
        return None
    return BASIS_LLM


def is_roundup(
    title: str,
    *,
    llm_article_type: str | None = None,
    category: str | None = None,
) -> bool:
    """見出しと LLM の article_type・category からまとめ記事かを判定する。"""
    return roundup_basis(title, llm_article_type=llm_article_type, category=category) is not None


#: category がまとめ記事を表す値
_ROUNDUP_CATEGORY_VALUE = "recap"


def is_roundup_article(
    title: str,
    *,
    kind: str | None = None,
    category: str | None = None,
) -> bool:
    """まとめ記事かの**共通の判定 (SSoT)**: 見出しの語 / article_kinds の roundup / category=recap。

    いずれか 1 つで True。LLM の article_type は信用しない (適合率が低い) ので渡さない。
    """
    if (kind or "").strip().lower() == ROUNDUP_KIND:
        return True
    if (category or "").strip().lower() == _ROUNDUP_CATEGORY_VALUE:
        return True
    return roundup_basis(title) == BASIS_TITLE


# ---------- 重要度の上限 (まとめ記事は記事全体として high にしない) ----------

CAP_ENV = "ROUNDUP_IMPORTANCE_CAP"
CAP_MODE_OFF = "off"
CAP_MODE_SHADOW = "shadow"
CAP_MODE_TITLE = "title"
CAP_MODE_ON = "on"


def cap_mode() -> str:
    """``ROUNDUP_IMPORTANCE_CAP`` を解釈する (既定 shadow = ログのみ)。

    - ``off`` / ``0``: 何もしない
    - ``shadow``: 落とす件数と記事をログに残すだけ
    - ``title``: 見出しの定期刊行の語で判定した記事だけ上限 medium (適合率 96%)
    - ``on`` / ``1``: LLM recap 層も含めて上限 medium (適合率 4〜5 割。単一事案も落とす)
    """
    raw = os.environ.get(CAP_ENV, CAP_MODE_SHADOW).strip().lower()
    if raw in ("0", CAP_MODE_OFF):
        return CAP_MODE_OFF
    if raw in ("1", CAP_MODE_ON):
        return CAP_MODE_ON
    if raw == CAP_MODE_TITLE:
        return CAP_MODE_TITLE
    return CAP_MODE_SHADOW


@dataclass(frozen=True)
class RoundupCapResult:
    importance: Importance
    basis: str | None  # 判定の根拠 (まとめ記事でなければ None)
    would_cap: bool  # high → medium に該当したか (shadow でも True)
    applied: bool  # 実際に importance を変えたか


def cap_roundup_importance(
    importance: Importance,
    title: str,
    *,
    llm_article_type: str | None = None,
    category: str | None = None,
    mode: str | None = None,
) -> RoundupCapResult:
    """まとめ記事の high を medium に下げる (要約の後・保存の前)。入力は変えない。"""
    effective = cap_mode() if mode is None else mode
    if effective == CAP_MODE_OFF or importance != "high":
        return RoundupCapResult(importance, None, False, False)
    basis = roundup_basis(title, llm_article_type=llm_article_type, category=category)
    if basis is None:
        return RoundupCapResult(importance, None, False, False)
    applicable = effective == CAP_MODE_ON or (effective == CAP_MODE_TITLE and basis == BASIS_TITLE)
    return RoundupCapResult("medium" if applicable else importance, basis, True, applicable)
