"""ローカル KB 衝突ガード・homonym_risk・特徴名判定・現地法人判定 (KB-1-05 / C4・H-C)。"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import yaml

from src.kb.normalize import JP_LEGAL_FORM_RE, SUBSIDIARY_WORDS, org_match_key

DEFAULT_HOMONYM_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "cti" / "kb_homonym_risk.yaml"
)

#: 一般語・ニュース頻出語 (単体で組織解決しない)。
GENERIC_STOPWORDS: frozenset[str] = frozenset(
    {
        "admin",
        "agency",
        "association",
        "authority",
        "bank",
        "center",
        "centre",
        "city",
        "cloud",
        "company",
        "corp",
        "corporation",
        "county",
        "cyber",
        "department",
        "digital",
        "enterprise",
        "federal",
        "foundation",
        "global",
        "government",
        "group",
        "health",
        "healthcare",
        "holdings",
        "hospital",
        "inc",
        "institute",
        "international",
        "limited",
        "llc",
        "ltd",
        "media",
        "ministry",
        "national",
        "network",
        "networks",
        "news",
        "office",
        "online",
        "organization",
        "police",
        "police department",
        "public",
        "research",
        "school",
        "security",
        "service",
        "services",
        "software",
        "solutions",
        "state",
        "system",
        "systems",
        "tech",
        "technology",
        "telecom",
        "trust",
        "university",
        "unknown",
        "自治体",
        "病院",
        "大学",
        "学校",
        "銀行",
        "企業",
        "会社",
        "組織",
        "政府",
        "省庁",
        "警察",
        "団体",
        "施設",
        "業者",
        "取引先",
        "関連会社",
        "子会社",
        "グループ",
        "ホールディングス",
    }
)

_EN_LEGAL_STRIP_RE = re.compile(
    r"(?<![a-z0-9\-])(?:inc|incorporated|corp|corporation|co|company|ltd|limited|llc|llp|"
    r"pllc|plc|gmbh|ag|sa|nv|bv|pty|pte|kk|oyj|ab|as|spa|srl|holdings?|group|hd)"
    r"\.?(?![a-z0-9\-])",
    re.IGNORECASE,
)
_CJK_CHAR_RE = re.compile(r"[\u3041-\u309f\u30a1-\u30ff\u4e00-\u9fff]")
_KANA_ONLY_RE = re.compile(r"^[\u3041-\u309f\u30a1-\u30ffー]+$")

#: 組織名内の現地法人マーカ (「日本〜」「〜ジャパン」「〜 Japan」「〜 UK」等)。
_LOCAL_SUBSIDIARY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?:^日本(?![語本])|ジャパン$|\bjapan\b|\(jp\)$)", re.IGNORECASE), "JP"),
    (re.compile(r"(?:\b(?:u\.?k\.?|united\s+kingdom)\b|英国)", re.IGNORECASE), "GB"),
    (re.compile(r"(?:\b(?:u\.?s\.?a?\.?|america)\b|米国)", re.IGNORECASE), "US"),
    (re.compile(r"(?:\bgermany\b|\bdeutschland\b)", re.IGNORECASE), "DE"),
    (re.compile(r"(?:\bfrance\b)", re.IGNORECASE), "FR"),
    (re.compile(r"(?:\baustralia\b)", re.IGNORECASE), "AU"),
    (re.compile(r"(?:\bcanada\b)", re.IGNORECASE), "CA"),
    (re.compile(r"(?:\bsingapore\b)", re.IGNORECASE), "SG"),
    (re.compile(r"(?:\bkorea\b)", re.IGNORECASE), "KR"),
    (re.compile(r"(?:\btaiwan\b)", re.IGNORECASE), "TW"),
    (re.compile(r"(?:\bhong\s+kong\b|香港)", re.IGNORECASE), "HK"),
    (re.compile(r"(?:\bnetherlands\b)", re.IGNORECASE), "NL"),
    (re.compile(r"(?:\bindia\b)", re.IGNORECASE), "IN"),
    (re.compile(r"(?:\bchina\b)", re.IGNORECASE), "CN"),
)


@lru_cache(maxsize=4)
def load_homonym_risk(path: Path = DEFAULT_HOMONYM_PATH) -> frozenset[str]:
    """全層共通の homonym_risk norm_key 集合を読み込む (C4)。"""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return frozenset()
    items = raw.get("homonym_risk") if isinstance(raw, dict) else []
    return frozenset(k for item in (items or []) if (k := org_match_key(str(item))))


def is_homonym_risk(norm_key: str, *, homonyms: frozenset[str] | None = None) -> bool:
    risk = load_homonym_risk() if homonyms is None else homonyms
    return norm_key in risk


def is_too_short_or_stopword(raw_name: str, norm_key: str) -> bool:
    """短語 (ASCII<=2 / 仮名<=2) または一般停止語なら True (Tier A 大文字完全一致は別途救済)。"""
    if not norm_key or norm_key in GENERIC_STOPWORDS:
        return True
    low = unicodedata.normalize("NFKC", raw_name or "").strip().lower()
    if low in GENERIC_STOPWORDS:
        return True
    if norm_key.isascii() and len(norm_key) <= 2:
        return True
    return bool(_KANA_ONLY_RE.match(norm_key) and len(norm_key) <= 2)


def is_distinctive_name(raw_name: str, norm_key: str) -> bool:
    """特徴的な固有名か判定する (H-C: 法人格・現地法人語を除去した後の語で計測)。

    - ASCII: 法人格/総称/現地法人語を除去後に **2 語以上かつ合計 8 文字以上**。
      (例: ``"Apex Inc."`` / ``"Delta Corp."`` は除去後 1 語になるため False!)
    - CJK: 法人格/総称/現地法人語を除去した ``norm_key`` が **4 文字以上** かつ停止語外。
      (例: ``"星光株式会社"`` / ``"大和株式会社"`` は除去後 2 文字になるため False!)
    """
    if not norm_key or norm_key in GENERIC_STOPWORDS or is_homonym_risk(norm_key):
        return False
    cleaned = unicodedata.normalize("NFKC", raw_name or "").strip()
    cleaned = JP_LEGAL_FORM_RE.sub(" ", cleaned)
    cleaned = _EN_LEGAL_STRIP_RE.sub(" ", cleaned)
    cleaned = SUBSIDIARY_WORDS.sub(" ", cleaned)
    cleaned = re.sub(r"\([^)]*\)", " ", cleaned)
    cleaned = re.sub(r"[^\w\u3041-\u309f\u30a1-\u30ff\u4e00-\u9fff]+", " ", cleaned).strip()
    if not cleaned:
        return False
    if _CJK_CHAR_RE.search(cleaned):
        core_cjk = org_match_key(cleaned)
        return len(core_cjk) >= 4 and core_cjk not in GENERIC_STOPWORDS
    tokens = [t for t in cleaned.split() if len(t) >= 2 and t.lower() not in GENERIC_STOPWORDS]
    return len(tokens) >= 2 and sum(len(t) for t in tokens) >= 8


def detect_local_subsidiary(raw_name: str) -> tuple[bool, str | None]:
    """組織名文字列から現地法人マーカ (日本〜 / 〜ジャパン / 〜 Japan 等) を検出する。"""
    text = unicodedata.normalize("NFKC", raw_name or "").strip()
    if not text:
        return False, None
    # 日本固有の本体名 (日本電気 / 日本郵政 / 日本航空 / 日本銀行 / 日本取引所等) 自体は
    # 現地法人ではないため、「日本」接頭辞は外来カタカナ/英字が続く場合のみ現地法人とみなす
    if text.startswith("日本") and len(text) > 2:
        rest = text[2:]
        if re.match(r"^[A-Za-z\u30a1-\u30ff]", rest):
            return True, "JP"
    for pat, iso in _LOCAL_SUBSIDIARY_PATTERNS:
        if iso == "JP" and text.startswith("日本"):
            continue
        if pat.search(text):
            return True, iso
    return False, None


def redact_entity_id(entity_id: str | None) -> str:
    """ログ・shadow イベント出力時に ``local:`` ID をマスクする (H12)。"""
    if not entity_id:
        return ""
    if entity_id.startswith("local:"):
        return "local:<redacted>"
    return entity_id
