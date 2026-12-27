"""取得拒否 (``host_blocked`` / ``access_denied``) 記事の決定論グラウンド関門 (2026-12-25)。

サイト側の明示拒否で RSS の概要 (約 113 字) しか取れない記事に LLM が長い要約や
推測の構造化欄を足して配信した不具合の根本対策。プロンプトではなく決定論の関門で、
見出し + 概要 (``body``) に根拠がある値だけを残す。

- ライブ取り込み (``briefing._summarize_and_build``) と既存記事の修正スクリプトが
  同じ関数 (SSoT) を呼ぶ。
- ``DENIED_REASONS`` 以外の記事 (全文取得・timeout 等) には一切適用しない。
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

from src.cti import victim_country_fill
from src.cti.nation_gazetteer import country_mention_positions, nations_in_text
from src.cti.taxonomy_normalizer import load_normalizer
from src.cti.ttp_evidence import filter_by_quotes, filter_llm_techniques, limit_techniques
from src.logging_config import get_logger
from src.pipeline.summary import (
    TITLE_JA_MAX,
    SummaryEvidenceOutput,
    SummaryOutput,
    _has_japanese_kana,
)
from src.tools import env

_log = get_logger(__name__)

#: JB-10: 遮断記事の決定論の被害国補完の旗 (shadow / 1 / 0)
DENIED_DETERMINISTIC_FILL_ENV = "DENIED_DETERMINISTIC_FILL"
#: JB-10: 遮断記事で適用を許す安全な規則 (org_legal_suffix / org_history は影の記録のみ)
DENIED_SAFE_RULES: frozenset[str] = frozenset({"jp_legal_form", "jp_notice_title"})

#: 取得拒否記事の軽量要約呼出の上限トークン (実測 288〜387 tok、暴走時の待ち時間を抑える)。
DENIED_SUMMARY_MAX_TOKENS = 800

_EN_MONTHS: dict[str, int] = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_YMD_JA_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_MD_JA_RE = re.compile(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_YMD_SLASH_RE = re.compile(r"(?<!\d)(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?!\d)")
_MD_EN_RE = re.compile(
    r"\b(" + "|".join(_EN_MONTHS) + r")[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})?",
    re.IGNORECASE,
)
_DM_EN_RE = re.compile(
    r"(?<![\d.])(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?"
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?,?\s*(\d{4})?",
    re.IGNORECASE,
)


def _en_dates(text: str) -> list[tuple[int, int, int | None]]:
    out: list[tuple[int, int, int | None]] = []
    for hit in _MD_EN_RE.finditer(text):
        hm = _EN_MONTHS[hit.group(1).lower()[:3]]
        hd = int(hit.group(2))
        hy = int(hit.group(3)) if hit.group(3) else None
        out.append((hm, hd, hy))
    for hit in _DM_EN_RE.finditer(text):
        hd = int(hit.group(1))
        hm = _EN_MONTHS[hit.group(2).lower()[:3]]
        hy = int(hit.group(3)) if hit.group(3) else None
        out.append((hm, hd, hy))
    return out


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").strip().casefold()


def is_text_grounded(value: str | None, source: str) -> bool:
    """``value`` が ``source`` (見出し + 概要) に文字として現れるか。"""
    needle = _norm(value or "")
    return bool(needle) and needle in _norm(source)


def is_country_grounded(country: str | None, source: str) -> bool:
    """国名 / ISO が ``source`` 内の言及 (``nation_gazetteer``) で裏付けられるか。"""
    raw = (country or "").strip()
    if not raw:
        return False
    iso, _ = load_normalizer().normalize_country(raw)
    if not iso:
        return is_text_grounded(raw, source)
    if iso in nations_in_text(source):
        return True
    _, positions = country_mention_positions(source)
    return iso in positions


def is_date_grounded(value: str | None, source: str) -> bool:
    """``YYYY-MM-DD`` が ``source`` に同じ日付として明記されているか。

    ``summary_grounding.ungrounded_dates`` は URL 断片や任意の整数を拾い緩すぎるため、
    構造化欄では年月日・月日の一致を厳密に見る。
    """
    if not value:
        return False
    m = _ISO_DATE_RE.match(value.strip())
    if not m:
        return False
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        date(year, month, day)
    except ValueError:
        return False
    norm_src = unicodedata.normalize("NFKC", source or "")
    for pat in (_YMD_SLASH_RE, _YMD_JA_RE):
        for hit in pat.finditer(norm_src):
            if (int(hit.group(1)), int(hit.group(2)), int(hit.group(3))) == (year, month, day):
                return True
    for hit in _MD_JA_RE.finditer(norm_src):
        if (int(hit.group(1)), int(hit.group(2))) == (month, day):
            return True
    for hm, hd, hy in _en_dates(norm_src):
        if (hm, hd) == (month, day) and (hy is None or hy == year):
            return True
    return False


def clamp_denied_summary(
    summary: SummaryOutput,
    *,
    original_title: str,
    body: str,
    article_id: str = "",
) -> SummaryOutput:
    """取得拒否記事の ``SummaryOutput`` を決定論で概要ベースに差し替え、根拠なし欄を空にする。"""
    source = f"{original_title or ''}\n{body or ''}"
    title_ja = (
        original_title.strip()[:TITLE_JA_MAX]
        if _has_japanese_kana(original_title or "") and original_title.strip()
        else summary.title_ja
    )
    safe_summary = body if body.strip() else summary.title_ja
    victim_orgs = [o for o in summary.victim_orgs if is_text_grounded(o, source)]
    victim_sector = (
        summary.victim_sector if is_text_grounded(summary.victim_sector, source) else None
    )
    victim_country = (
        summary.victim_country if is_country_grounded(summary.victim_country, source) else None
    )
    victim_city = summary.victim_city if is_text_grounded(summary.victim_city, source) else None
    involved_countries = [c for c in summary.involved_countries if is_country_grounded(c, source)]
    iocs = [ioc for ioc in summary.iocs if is_text_grounded(ioc, source)]
    malware_families = [m for m in summary.malware_families if is_text_grounded(m, source)]
    tools = [t for t in summary.tools if is_text_grounded(t, source)]
    event_date = summary.event_date if is_date_grounded(summary.event_date, source) else None
    event_date_basis = summary.event_date_basis if event_date else None
    compromise_date = (
        summary.compromise_date if is_date_grounded(summary.compromise_date, source) else None
    )

    update: dict[str, object] = {
        "title_ja": title_ja,
        "summary": safe_summary,
        "bluf": "",
        "analyst_note": None,
        "remediation": None,
        "victim_orgs": victim_orgs,
        "victim_sector": victim_sector,
        "victim_country": victim_country,
        "victim_city": victim_city,
        "involved_countries": involved_countries,
        "iocs": iocs,
        "malware_families": malware_families,
        "tools": tools,
        "diamond": {},
        "event_date": event_date,
        "event_date_basis": event_date_basis,
        "compromise_date": compromise_date,
    }

    if isinstance(summary, SummaryEvidenceOutput):
        kept_ev = [e for e in summary.mitre_evidence if is_text_grounded(e.quote, source)]
        pairs = [(e.technique, e.quote) for e in kept_ev]
        kept_techs = filter_by_quotes(
            list(summary.mitre_techniques), pairs, source, article_id=article_id
        )
        kept_techs = limit_techniques(kept_techs, pairs, source, article_id=article_id)
        kept_set = set(kept_techs)
        update["mitre_techniques"] = kept_techs
        update["mitre_evidence"] = [e for e in kept_ev if e.technique in kept_set]
    else:
        kept_techs = filter_llm_techniques(
            list(summary.mitre_techniques), source, article_id=article_id
        )
        update["mitre_techniques"] = limit_techniques(kept_techs, [], source, article_id=article_id)

    return summary.model_copy(update=update)


def _denied_fill_mode() -> str:
    raw = env.flag(DENIED_DETERMINISTIC_FILL_ENV, "shadow").strip().lower()
    if raw == "shadow":
        return "shadow"
    if raw in ("1", "on", "true", "yes"):
        return "1"
    if raw in ("0", "off", "false", "no"):
        return "0"
    return "0"


def fill_denied_victim_country(
    summary: SummaryOutput,
    title: str,
    feed_text: str,
    country_iso: str | None,
    country_raw: str | None,
    *,
    article_id: str | None = None,
) -> tuple[str | None, str | None]:
    """JB-10: 遮断記事の見出し+配信元概要だけから決定論で被害国を補完 (既定 shadow)。

    LLM の要約 (``summary.summary``) は渡さず、配信元の概要 (``feed_text``) を使う。
    ``org_history`` は渡さない。``DENIED_SAFE_RULES`` 以外は影の記録のみ。
    """
    if country_iso:
        return country_iso, country_raw
    mode = _denied_fill_mode()
    if mode == "0":
        return country_iso, country_raw
    fill = victim_country_fill.infer_victim_country(
        article_type=summary.article_type,
        category=summary.category,
        victim_orgs=summary.victim_orgs or [],
        title=title,
        summary=feed_text,
        org_history=None,
    )
    if fill is None:
        return country_iso, country_raw
    safe = fill.rule in DENIED_SAFE_RULES
    _log.info(
        "denied_victim_fill_shadow",
        article_id=article_id or "",
        rule=fill.rule,
        iso=fill.iso,
        safe=safe,
        mode=mode,
    )
    if mode == "1" and safe:
        return fill.iso, f"{victim_country_fill.INFERRED_RAW_PREFIX}{fill.rule}"
    return country_iso, country_raw


__all__ = [
    "DENIED_DETERMINISTIC_FILL_ENV",
    "DENIED_SAFE_RULES",
    "DENIED_SUMMARY_MAX_TOKENS",
    "clamp_denied_summary",
    "fill_denied_victim_country",
    "is_country_grounded",
    "is_date_grounded",
    "is_text_grounded",
]
