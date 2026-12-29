"""ローカル KB 共通の正規化関数・ホスト/ドメイン規則・法人格法域判定 (KB-1-02 / H6・H-C)。"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse

from src.cti.org_normalizer import (
    NORM_VERSION as NORM_VERSION,
)
from src.cti.org_normalizer import (
    SUBSIDIARY_WORDS as SUBSIDIARY_WORDS,
)
from src.cti.org_normalizer import (
    org_match_key as org_match_key,
)

#: 共有ホスティング・SNS・汎用プラットフォーム (公式ドメイン逆引き・IOC 除外から遮断、H6)。
SHARED_HOST_DOMAINS: frozenset[str] = frozenset(
    {
        "amazonaws.com",
        "appspot.com",
        "azurewebsites.net",
        "bit.ly",
        "blogspot.com",
        "cloudfront.net",
        "facebook.com",
        "fb.com",
        "github.com",
        "github.io",
        "gitlab.io",
        "google.com",
        "instagram.com",
        "linkedin.com",
        "medium.com",
        "netlify.app",
        "notion.site",
        "pages.dev",
        "sites.google.com",
        "t.co",
        "t.me",
        "tiktok.com",
        "tinyurl.com",
        "twitter.com",
        "vercel.app",
        "web.app",
        "wikipedia.org",
        "wixsite.com",
        "wordpress.com",
        "x.com",
        "youtu.be",
        "youtube.com",
    }
)

#: 登録ドメインでの広域一致を禁止し、full_host 完全一致のみ許可する公的・教育サフィックス (H6)。
FULL_HOST_ONLY_SUFFIXES: tuple[str, ...] = (
    ".lg.jp",
    ".go.jp",
    ".ac.jp",
    ".ed.jp",
    ".gov.uk",
    ".gov.au",
    ".gov.sg",
    ".gov.in",
    ".gov.tw",
    ".gov.cn",
    ".gov",
    ".edu",
    ".mil",
)

#: 2 ラベルのパブリックサフィックス代表集合 (オフライン reg_domain 抽出用)。
_TWO_LABEL_TLDS: frozenset[str] = frozenset(
    {
        "co.jp",
        "or.jp",
        "ne.jp",
        "ac.jp",
        "go.jp",
        "lg.jp",
        "ed.jp",
        "gr.jp",
        "ad.jp",
        "co.uk",
        "org.uk",
        "gov.uk",
        "ac.uk",
        "com.au",
        "net.au",
        "org.au",
        "gov.au",
        "edu.au",
        "co.kr",
        "or.kr",
        "go.kr",
        "com.tw",
        "org.tw",
        "gov.tw",
        "edu.tw",
        "com.cn",
        "org.cn",
        "gov.cn",
        "edu.cn",
        "com.sg",
        "gov.sg",
        "com.hk",
        "gov.hk",
        "com.br",
        "gov.br",
        "co.in",
        "gov.in",
        "co.nz",
        "govt.nz",
        "co.za",
        "co.il",
        "com.mx",
        "com.tr",
    }
)

_HOST_VALID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9-]+)+$")

#: 法人格接尾辞 → 法域 (国集合)。単一国のときのみ country_only 裏付けに使える (H-C)。
JP_LEGAL_FORM_RE: re.Pattern[str] = re.compile(
    r"株式会社|\(株\)|（株）|㈱|有限会社|\(有\)|（有）|合同会社|合資会社|合名会社|"
    r"一般社団法人|一般財団法人|公益社団法人|公益財団法人|学校法人|社会福祉法人|"
    r"医療法人|特定非営利活動法人|国立大学法人|独立行政法人|地方独立行政法人"
)

_LEGAL_JURISDICTIONS: tuple[tuple[re.Pattern[str], frozenset[str]], ...] = (
    (JP_LEGAL_FORM_RE, frozenset({"JP"})),
    (re.compile(r"(?<!\()\bPty\.?\s*Ltd\b", re.IGNORECASE), frozenset({"AU"})),
    (re.compile(r"\bS\.p\.A\b|\bSpA\b"), frozenset({"IT"})),
    (re.compile(r"Sp\.\s*z\s*o\.\s*o\.", re.IGNORECASE), frozenset({"PL"})),
    (re.compile(r"\bGmbH\b|\bAG\b"), frozenset({"DE", "AT", "CH"})),
    (re.compile(r"\bK\.?K\.?\b"), frozenset({"JP"})),
    (
        re.compile(r"\b(?:Inc\.?|LLC|Corp\.?|Corporation|Ltd\.?|PLC|S\.A\.|B\.V\.)\b", re.I),
        frozenset(),
    ),
)


def extract_host_and_reg_domain(raw_url_or_host: str) -> tuple[str, str, bool] | None:
    """URL/ホストから ``(full_host, reg_domain, is_shared_host)`` を返す。不正値は None。

    - ``full_host``: 小文字化し先頭 ``www.`` のみ除去 (例 ``city.osaka.lg.jp``, ``sony.co.jp``)
    - ``reg_domain``: 登録ドメイン (例 ``osaka.lg.jp``, ``sony.co.jp``)
    - ``is_shared_host``: 共有ホスティング・SNS 該当なら True (逆引き・IOC 除外に使わない)
    """
    s = unicodedata.normalize("NFKC", (raw_url_or_host or "").strip()).lower()
    if not s:
        return None
    if "://" not in s:
        s = f"https://{s}"
    parsed = urlparse(s)
    host = (parsed.hostname or "").strip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host or not _HOST_VALID_RE.match(host):
        return None
    parts = host.split(".")
    if len(parts) < 2:
        return None
    last2 = ".".join(parts[-2:])
    reg_domain = ".".join(parts[-3:]) if last2 in _TWO_LABEL_TLDS and len(parts) >= 3 else last2
    is_shared = host in SHARED_HOST_DOMAINS or reg_domain in SHARED_HOST_DOMAINS
    return host, reg_domain, is_shared


def is_full_host_only(host: str) -> bool:
    """公的・教育ドメイン等で full_host 完全一致のみを要求すべきか (H6)。"""
    low = (host or "").strip().lower()
    return any(low.endswith(sfx) for sfx in FULL_HOST_ONLY_SUFFIXES)


def detect_legal_form_jurisdiction(raw_name: str) -> tuple[bool, frozenset[str]]:
    """原文の法人格有無と法域集合を返す (H-C)。

    戻り値: ``(has_legal_form, jurisdiction_isos)``。
    多国籍で法域が絞れない法人格 (Inc./Ltd. 等) は ``(True, frozenset())``。
    """
    text = unicodedata.normalize("NFKC", raw_name or "")
    for pat, isos in _LEGAL_JURISDICTIONS:
        if pat.search(text):
            return True, isos
    return False, frozenset()


def has_japanese_legal_form(raw_name: str) -> bool:
    """原文に日本の法人格接尾辞があるか。"""
    return JP_LEGAL_FORM_RE.search(unicodedata.normalize("NFKC", raw_name or "")) is not None
