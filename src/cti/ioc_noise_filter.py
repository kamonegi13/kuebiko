"""Phase 1 緊急是正: IOC 誤抽出ノイズフィルタ (P0-05b `ioc_audit` 48% 誤抽出対策)。

P0-05b Opus 盲検 50 件で発覚した 24 件 (48%) の誤抽出 IOC の主因:
1. ファイル名拡張子のドメイン誤認 (``tpcp.tar.gz``, ``Pawns.app``, ``payload.zip`` 等)
2. 攻撃者インフラではない大手正規共有基盤・公式ドメイン (``office.com``, ``workers.dev`` 等)
3. 被害企業/自治体の正規ドメイン (``ioc_victim_filter.py`` + ``KB_VICTIM_DOMAIN_FILTER`` 連携)

本モジュールは ``ioc_source_filter.is_source_reference`` から呼ばれる軽量・決定論フィルタとして、
明らかなファイル名誤認・正規共有基盤ノイズを構造的に遮断する。
"""

from __future__ import annotations

import re

#: ドメイン末尾として誤認されやすいファイル拡張子パターン (例: foo.tar.gz, bar.zip, evil.exe)
_FILENAME_EXT_RE = re.compile(
    r"\.(?:tar\.gz|tgz|gz|zip|rar|7z|exe|dll|sys|msi|apk|ipa|jar|war|"
    r"py|pyc|js|mjs|cjs|ts|sh|ps1|bat|cmd|vbs|doc|docx|xls|xlsx|ppt|pptx|"
    r"pdf|txt|csv|json|xml|yaml|yml|ini|cfg|conf|log|tmp|bak|bin|iso|img|dmg|deb|rpm)$",
    re.IGNORECASE,
)

#: 単独ドメインとしては IOC に適さない大手正規共有基盤・公式インフラ (完全一致またはサブドメイン)
BENIGN_SHARED_INFRA_DOMAINS: frozenset[str] = frozenset(
    {
        "office.com",
        "office365.com",
        "microsoft.com",
        "microsoftonline.com",
        "windows.net",
        "azure.com",
        "google.com",
        "googleapis.com",
        "gstatic.com",
        "apple.com",
        "icloud.com",
        "amazon.com",
        "amazonaws.com",
        "cloudflare.com",
        "workers.dev",
        "pages.dev",
        "github.com",
        "githubusercontent.com",
        "gitlab.com",
        "bitbucket.org",
        "dropbox.com",
        "slack.com",
        "discord.com",
        "discordapp.com",
        "zoom.us",
        "linkedin.com",
        "facebook.com",
        "twitter.com",
        "x.com",
        "youtube.com",
        "wikipedia.org",
        "w3.org",
        "iana.org",
        "example.com",
        "example.org",
        "example.net",
        "localhost",
    }
)


def is_filename_misparsed_as_domain(host: str) -> bool:
    """``tpcp.tar.gz`` 等のファイル名がドメイン誤認されていれば True。"""
    h = (host or "").strip().lower().rstrip(".")
    if not h or "." not in h:
        return False
    return bool(_FILENAME_EXT_RE.search(h))


def is_benign_shared_infra(host: str) -> bool:
    """大手正規共有基盤 (``office.com``, ``workers.dev`` 等) の bare ドメインまたは配下なら True。

    ※攻撃者が悪用した具体的 URL パス (``https://evil.workers.dev/stage2``) の URL 全体ではなく、
      bare ドメイン (``workers.dev`` や ``office.com``) が ``ioc_domain`` に混入するノイズを抑止。
    """
    h = (host or "").strip().lower().rstrip(".")
    if h.startswith("www."):
        h = h[4:]
    if not h:
        return False
    if h in BENIGN_SHARED_INFRA_DOMAINS:
        return True
    return any(h.endswith(f".{dom}") for dom in BENIGN_SHARED_INFRA_DOMAINS)


def is_noisy_ioc_host(value: str, *, kind: str = "ioc_domain") -> bool:
    """IOC ホスト値が明白な誤抽出ノイズ (ファイル名誤認・共有基盤 bare domain) なら True。"""
    raw = (value or "").strip()
    if not raw:
        return False
    from src.cti.ioc_source_filter import normalize_host

    host = normalize_host(raw)
    if not host:
        return False
    if is_filename_misparsed_as_domain(host):
        return True
    # ioc_domain の場合は正規共有基盤 (workers.dev / office.com 等) を除外
    # (ioc_url は具体的な攻撃者パスを持ちうるため、root ドメイン完全一致のみ除外)
    if kind == "ioc_domain":
        return is_benign_shared_infra(host)
    return host in BENIGN_SHARED_INFRA_DOMAINS


__all__ = [
    "BENIGN_SHARED_INFRA_DOMAINS",
    "is_benign_shared_infra",
    "is_filename_misparsed_as_domain",
    "is_noisy_ioc_host",
]
