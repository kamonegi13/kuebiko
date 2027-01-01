"""Tier0 公開面 fail-closed 安全フィルタ (Phase 1-04 + 2027-01-01 根治 v3)。

公開面 (/news, /app 写し, 地図ドリル, 検索索引) へ出力する全エントリに対し、
以下の安全契約を fail-closed で強制する。

- **主防御は SQL 層での非公開遮断**、**自由文マスクは補助防御** (別名・表記揺れの漏れを補完)。
- **実名公開可 (`is_public_confirmed_victim`) 単一 SSoT**:
  1. ``confirmation == 'confirmed'``、または
  2. ``confirmation == 'possible'`` かつ ``access_confirmed=True`` かつ ``role == 'subject'``
     かつ信頼済ソース (``social`` / リーク追跡 / ``adversary_official`` / ``claimed_only`` 以外)。
- **非組織名除外 (完全一致のみ)**: ``countries.yaml`` の国名・別名および ``_UNNAMED`` 一般表現は
  マスク対象からも確定被害カウントからも除外する。
- **F1 / F7 単一パス最長一致置換**: 英字名は ASCII 英数字境界を英数字端のみに付け、
  ``confirmed`` 保護語と ``MASK_PLACEHOLDER`` 自身を壊さない 1 パス置換を行う。
"""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import yaml

#: 被害組織の未確認実名露出リスクがあるカテゴリ (fail-closed 対象)
VICTIM_INCIDENT_CATEGORIES: frozenset[str] = frozenset(
    {
        "breach",
        "ransomware",
        "intrusion",
        "disruption",
        "incident",
        "incident_breach",
        "data_breach",
        "extortion",
    }
)

MASK_PLACEHOLDER = "[未確認組織]"

_COUNTRIES_YAML = Path(__file__).resolve().parents[2] / "config" / "cti" / "countries.yaml"
_GENERIC_PLACEHOLDER_NAMES: frozenset[str] = frozenset(
    {"名前の無い組織", "不明", "未特定", "未確認組織", "unknown", "unnamed", "n/a", "none"}
)


def normalize_org_name(name: str) -> str:
    """組織名照合用の正規化 (NFKC + 前後空白除去 + casefold)。"""
    return unicodedata.normalize("NFKC", str(name or "")).strip().casefold()


@functools.lru_cache(maxsize=1)
def country_exact_names() -> frozenset[str]:
    """``config/cti/countries.yaml`` の国名・別名 (正規化済、完全一致判定専用)。"""
    out: set[str] = set()
    if not _COUNTRIES_YAML.is_file():
        return frozenset()
    raw = yaml.safe_load(_COUNTRIES_YAML.read_text(encoding="utf-8")) or {}
    canonical = raw.get("canonical") if isinstance(raw, dict) else None
    if not isinstance(canonical, dict):
        return frozenset()
    for iso, spec in canonical.items():
        if isinstance(iso, str) and len(iso.strip()) >= 2:
            out.add(normalize_org_name(iso))
        if not isinstance(spec, dict):
            continue
        disp = spec.get("display")
        if isinstance(disp, str) and disp.strip():
            out.add(normalize_org_name(disp))
        aliases = spec.get("aliases")
        if isinstance(aliases, list):
            for al in aliases:
                if isinstance(al, str) and al.strip():
                    out.add(normalize_org_name(al))
    return frozenset(out)


def is_non_org_victim_name(name: str) -> bool:
    """国名単独 (``countries.yaml``) または汎用プレースホルダへの **完全一致** なら True。

    ``兵庫県立人と自然の博物館`` や ``日本のデジタル庁`` のように ``の`` を含む実在組織名・
    公的機関名を誤って落とさないよう、曖昧な部分一致や ``.+の.+`` 正規表現は使わない。
    """
    cleaned = unicodedata.normalize("NFKC", str(name or "")).strip()
    if not cleaned:
        return True
    norm = cleaned.casefold()
    return norm in country_exact_names() or norm in _GENERIC_PLACEHOLDER_NAMES


@dataclass(frozen=True)
class VictimConfirmation:
    """公開面判定に使う被害組織確認度レコード。"""

    org_name: str
    confirmation: str  # 'confirmed' | 'claimed_only' | 'possible' | ''
    aliases: tuple[str, ...] = ()
    access_confirmed: bool = False
    role: str = "subject"
    trusted_source: bool = False


@dataclass(frozen=True)
class PublicSafetyDecision:
    """公開面安全フィルタの判定結果。"""

    allowed: bool
    reason: str
    masked_count: int = 0
    sanitized_fields: Mapping[str, str] = field(default_factory=dict)


def is_public_confirmed_victim(v: VictimConfirmation) -> bool:
    """被害組織行 1 件が公開面で実名許容されるか (単一 SSoT 判定)。"""
    if is_non_org_victim_name(v.org_name):
        return False
    conf = str(v.confirmation or "").strip().lower()
    if conf == "confirmed":
        return True
    return (
        conf == "possible"
        and bool(v.access_confirmed)
        and str(v.role or "").strip().lower() == "subject"
        and bool(v.trusted_source)
    )


def is_grok_only_sources(source_types: Sequence[str]) -> bool:
    """根拠記事の ``source_type`` が 1 件以上あり、かつ全て ``grok`` のみなら True。"""
    normalized = [str(s or "").strip().lower() for s in source_types if str(s or "").strip()]
    return bool(normalized) and all(s == "grok" for s in normalized)


def is_public_suppressed(record: Mapping[str, object]) -> bool:
    """DB の緊急パージ列 ``public_suppressed`` が立っていれば True。"""
    raw = record.get("public_suppressed")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, int):
        return raw != 0
    return str(raw or "").strip().lower() in {"1", "true", "yes"}


def confirmed_victim_names(victims: Sequence[VictimConfirmation]) -> tuple[str, ...]:
    """公開許容された被害組織名と別名を長い順に返す (F7 保護語用)。"""
    names: set[str] = set()
    for v in victims:
        if not is_public_confirmed_victim(v):
            continue
        for candidate in (v.org_name, *v.aliases):
            cleaned = candidate.strip()
            if len(cleaned) >= 2 and not is_non_org_victim_name(cleaned):
                names.add(cleaned)
    return tuple(sorted(names, key=len, reverse=True))


def unconfirmed_victim_names(victims: Sequence[VictimConfirmation]) -> tuple[str, ...]:
    """公開非許容の被害組織名と別名を長い順に返す (同一集合内で confirmed の名は除外)。"""
    confirmed_norm = {normalize_org_name(n) for n in confirmed_victim_names(victims)}
    names: set[str] = set()
    for v in victims:
        if is_public_confirmed_victim(v):
            continue
        for candidate in (v.org_name, *v.aliases):
            cleaned = candidate.strip()
            if len(cleaned) < 2 or is_non_org_victim_name(cleaned):
                continue
            if normalize_org_name(cleaned) in confirmed_norm:
                continue
            names.add(cleaned)
    return tuple(sorted(names, key=len, reverse=True))


def _is_ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _name_pattern_str(name: str) -> str:
    """英数字端のみ ASCII 英数字境界を付ける (F1: 日本語隣接 `Acmeが` や `Acme Inc.` に対応)。"""
    escaped = re.escape(name)
    prefix = r"(?<![A-Za-z0-9])" if _is_ascii_alnum(name[0]) else ""
    suffix = r"(?![A-Za-z0-9])" if _is_ascii_alnum(name[-1]) else ""
    return f"{prefix}{escaped}{suffix}"


def _name_pattern(name: str) -> re.Pattern[str]:
    flags = re.IGNORECASE if name.isascii() else 0
    return re.compile(_name_pattern_str(name), flags)


def scrub_unconfirmed_names(
    text: str,
    forbidden_names: Iterable[str],
    *,
    protected_names: Iterable[str] = (),
) -> tuple[str, int]:
    """自由文から未確認組織名を 1 パス最長一致で ``MASK_PLACEHOLDER`` へ置換する (F1/F7)。

    ``MASK_PLACEHOLDER`` 自身と ``protected_names`` (確定済組織名) は保護語としてそのまま残し、
    短い未確認名による confirmed 名やプレースホルダ破壊を防ぐ。
    """
    if not text:
        return text, 0
    forb_list = [n.strip() for n in forbidden_names if n and len(n.strip()) >= 2]
    if not forb_list:
        return text, 0

    prot_norm: set[str] = {normalize_org_name(MASK_PLACEHOLDER)}
    entries: list[tuple[str, bool]] = [(MASK_PLACEHOLDER, True)]
    seen_norm: set[str] = {normalize_org_name(MASK_PLACEHOLDER)}

    for p in protected_names:
        cleaned = str(p or "").strip()
        if len(cleaned) >= 2:
            key = normalize_org_name(cleaned)
            prot_norm.add(key)
            if key not in seen_norm:
                seen_norm.add(key)
                entries.append((cleaned, True))

    for f in forb_list:
        key = normalize_org_name(f)
        if key in prot_norm or key in seen_norm:
            continue
        seen_norm.add(key)
        entries.append((f, False))

    if not any(not is_prot for _, is_prot in entries):
        return text, 0

    # 長い語を先頭に並べて 1 パス最長一致 (同長なら保護語優先)
    entries.sort(key=lambda item: (-len(item[0]), 0 if item[1] else 1))
    parts: list[str] = []
    for idx, (term, _) in enumerate(entries):
        pat = _name_pattern_str(term)
        if term.isascii():
            pat = f"(?i:{pat})"
        parts.append(f"(?P<g{idx}>{pat})")
    combined = re.compile("|".join(parts))
    is_protected_group = {f"g{idx}": is_prot for idx, (_, is_prot) in enumerate(entries)}

    total = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal total
        grp = match.lastgroup
        if grp is not None and is_protected_group.get(grp, False):
            return match.group(0)
        total += 1
        return MASK_PLACEHOLDER

    out = combined.sub(_replace, text)
    return out, total


def is_unresolved_victim_incident(
    category: str,
    victims: Sequence[VictimConfirmation],
    *,
    checked: bool = False,
    no_victim_scope: bool = False,
) -> bool:
    """被害事案カテゴリで公開可被害レコードが不在なら True (F3/F8 SQL 層と同契約)。"""
    if str(category or "").strip().lower() not in VICTIM_INCIDENT_CATEGORIES:
        return False
    if no_victim_scope:
        return False
    org_victims = [v for v in victims if not is_non_org_victim_name(v.org_name)]
    if not org_victims:
        return not checked
    return not any(is_public_confirmed_victim(v) for v in org_victims)


def evaluate_public_entry(
    *,
    category: str,
    source_types: Sequence[str],
    victims: Sequence[VictimConfirmation],
    text_fields: Mapping[str, str],
    public_suppressed: bool = False,
    drop_if_masked: bool = False,
    checked: bool = False,
    no_victim_scope: bool = False,
) -> PublicSafetyDecision:
    """公開面 1 エントリに対する fail-closed 総合判定を行う。"""
    if public_suppressed:
        return PublicSafetyDecision(allowed=False, reason="public_suppressed", sanitized_fields={})
    if is_grok_only_sources(source_types):
        return PublicSafetyDecision(allowed=False, reason="grok_only_sources", sanitized_fields={})
    if is_unresolved_victim_incident(
        category, victims, checked=checked, no_victim_scope=no_victim_scope
    ):
        return PublicSafetyDecision(
            allowed=False, reason="unresolved_victim_incident", sanitized_fields={}
        )

    protected = confirmed_victim_names(victims)
    forbidden = unconfirmed_victim_names(victims)
    sanitized: dict[str, str] = {}
    masked_total = 0
    for key, val in text_fields.items():
        cleaned, cnt = scrub_unconfirmed_names(val or "", forbidden, protected_names=protected)
        sanitized[key] = cleaned
        masked_total += cnt

    if drop_if_masked and masked_total > 0:
        return PublicSafetyDecision(
            allowed=False,
            reason="contains_unconfirmed_org",
            masked_count=masked_total,
            sanitized_fields=sanitized,
        )
    return PublicSafetyDecision(
        allowed=True,
        reason="ok_masked" if masked_total > 0 else "ok",
        masked_count=masked_total,
        sanitized_fields=sanitized,
    )


__all__ = [
    "MASK_PLACEHOLDER",
    "VICTIM_INCIDENT_CATEGORIES",
    "PublicSafetyDecision",
    "VictimConfirmation",
    "confirmed_victim_names",
    "country_exact_names",
    "evaluate_public_entry",
    "is_grok_only_sources",
    "is_non_org_victim_name",
    "is_public_confirmed_victim",
    "is_public_suppressed",
    "is_unresolved_victim_incident",
    "normalize_org_name",
    "scrub_unconfirmed_names",
    "unconfirmed_victim_names",
]
