"""IOC 構文・ファイル名・TLD 検証の単一 SSoT (P4-10a-W1)。

``ioc_extractor.py`` / ``persistence.py`` / ``stix_from_briefing.py`` / ``stix/facts.py`` で
共有する純粋な構文・型分類関数をここに集約する (ファイル肥大化防止・1 事実 1 所有者)。
"""

from __future__ import annotations

import re

from src.cti.iana_tlds import is_valid_domain_tld

# 非 TLD 拡張子 (exe/dll/js/nls/pkg/service 等): ドット数に依らず常にファイル名
# (PhotoCache_v1.4.2.59.exe / mh-vendors-1.a9062d7.js / tpcp.tar.gz 等の多ドットも遮断)。
_NON_TLD_FILE_EXTENSIONS: frozenset[str] = frozenset(
    {
        "exe",
        "dll",
        "sys",
        "js",
        "mjs",
        "cjs",
        "ts",
        "vbs",
        "vbe",
        "ps1",
        "psm1",
        "bat",
        "cmd",
        "lnk",
        "hta",
        "jar",
        "war",
        "msi",
        "scr",
        "cpl",
        "ocx",
        "txt",
        "log",
        "dat",
        "tmp",
        "bak",
        "bin",
        "doc",
        "docx",
        "docm",
        "xls",
        "xlsx",
        "xlsm",
        "ppt",
        "pptx",
        "pdf",
        "rtf",
        "rar",
        "7z",
        "gz",
        "tgz",
        "tar",
        "iso",
        "img",
        "vhd",
        "vhdx",
        "dmg",
        "apk",
        "ipa",
        "deb",
        "rpm",
        "json",
        "xml",
        "csv",
        "ini",
        "cfg",
        "conf",
        "config",
        "yaml",
        "yml",
        "php",
        "asp",
        "aspx",
        "jsp",
        "elf",
        "dylib",
        "db",
        "sqlite",
        "lua",
        "wsf",
        "reg",
        "chm",
        "nls",
        "pkg",
        "service",
        "plist",
        "efi",
        "pth",
        "pyc",
        "png",
        "jpg",
        "jpeg",
        "gif",
        "svg",
        "lock",
    }
)
# 実在 TLD と衝突する拡張子 (py/sh/zip/so/pl): ドット 1 つ (install.sh / nable_wrapper.pl)
# のみ決定論でファイル名扱いとし、多ドット (api.example.pl 等) は LLM 審査へ残す。
_TLD_COLLIDING_FILE_EXTENSIONS: frozenset[str] = frozenset({"py", "sh", "zip", "so", "pl"})
_FILE_EXTENSIONS: frozenset[str] = _NON_TLD_FILE_EXTENSIONS | _TLD_COLLIDING_FILE_EXTENSIONS

#: IOC 値分類用パターン (persistence.py / stix_from_briefing.py の単一 SSoT)
_IOC_CLASSIFY_IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?$")
_IOC_CLASSIFY_SHA256_RE = re.compile(r"^[a-fA-F0-9]{64}$")
_IOC_CLASSIFY_SHA1_RE = re.compile(r"^[a-fA-F0-9]{40}$")
_IOC_CLASSIFY_MD5_RE = re.compile(r"^[a-fA-F0-9]{32}$")
_IOC_CLASSIFY_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
# DNS ラベルには C2 / DNS トンネリング等で `_` が実在するため許容し、TLD は別途厳密検証する。
_IOC_CLASSIFY_DOMAIN_RE = re.compile(r"^[a-zA-Z0-9_][a-zA-Z0-9.\-_]*\.[a-zA-Z0-9\-]{2,}$")


def looks_like_filename(value: str) -> bool:
    """ファイル名がドメインとして誤認された文字列か (多ドット対応)。"""
    text = value.strip().rstrip(".")
    if not text or "." not in text or "/" in text or ":" in text or " " in text:
        return False
    ext = text.rsplit(".", 1)[1].lower()
    if ext in _NON_TLD_FILE_EXTENSIONS:
        return True
    return text.count(".") == 1 and ext in _TLD_COLLIDING_FILE_EXTENSIONS


def is_valid_ioc_domain(value: str) -> bool:
    """``value`` が IOC ドメインとして構文・TLD ともに妥当か (単一 SSoT)。"""
    text = value.strip().rstrip(".")
    if not text or "/" in text or ":" in text or ".." in text:
        return False
    if looks_like_filename(text):
        return False
    if not _IOC_CLASSIFY_DOMAIN_RE.match(text):
        return False
    return is_valid_domain_tld(text)


def classify_ioc_value(value: str) -> str | None:
    """単一 IOC 文字列の種別を返す SSoT (ioc_ip/ioc_sha*/ioc_md5/ioc_url/ioc_domain)。"""
    v = value.strip()
    if not v:
        return None
    if _IOC_CLASSIFY_IPV4_RE.match(v):
        return "ioc_ip"
    if _IOC_CLASSIFY_SHA256_RE.match(v):
        return "ioc_sha256"
    if _IOC_CLASSIFY_SHA1_RE.match(v):
        return "ioc_sha1"
    if _IOC_CLASSIFY_MD5_RE.match(v):
        return "ioc_md5"
    if _IOC_CLASSIFY_URL_RE.match(v):
        return "ioc_url"
    if is_valid_ioc_domain(v):
        return "ioc_domain"
    return None


__all__ = [
    "_FILE_EXTENSIONS",
    "_IOC_CLASSIFY_IPV4_RE",
    "_NON_TLD_FILE_EXTENSIONS",
    "_TLD_COLLIDING_FILE_EXTENSIONS",
    "classify_ioc_value",
    "is_valid_ioc_domain",
    "looks_like_filename",
]
