"""Tier0 公開面 fail-closed 安全フィルタ (Phase 1-04)。

公開面 (/news, /app 写し, 地図ラベル, 検索索引) へ出力する全エントリに対し、
以下の安全契約を fail-closed で強制する:

1. ``public_suppressed == 1`` の記事・事象は常に非公開。
2. 構成ソースがすべて ``grok`` のみ (Grok 単独根拠) のエントリは非公開。
3. 被害事案カテゴリ (breach/ransomware/intrusion/disruption/incident) でありながら
   ``article_victims`` (被害レコード) が 0 件または ``confirmed`` 被害組織が 1 件も
   存在しない場合は、自由文への未確認実名混入を防ぐため非公開 (fail-closed)。
4. ``confirmed`` 以外の被害組織名 (``claimed_only`` / ``possible`` / 未判定) が
   見出し・要約・本文・地図ラベル・検索索引に含まれる場合は、一般表現へマスクするか
   エントリ自体を除外する。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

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


@dataclass(frozen=True)
class VictimConfirmation:
    """公開面判定に使う最小の被害組織確認度レコード。"""

    org_name: str
    confirmation: str  # 'confirmed' | 'claimed_only' | 'possible' | ''
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class PublicSafetyDecision:
    """公開面安全フィルタの判定結果。"""

    allowed: bool
    reason: str
    masked_count: int = 0
    sanitized_fields: Mapping[str, str] = field(default_factory=dict)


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


def unconfirmed_victim_names(victims: Sequence[VictimConfirmation]) -> tuple[str, ...]:
    """``confirmation != 'confirmed'`` の被害組織名と別名を長い順に返す。"""
    names: set[str] = set()
    for v in victims:
        if str(v.confirmation or "").strip().lower() == "confirmed":
            continue
        for candidate in (v.org_name, *v.aliases):
            cleaned = candidate.strip()
            if len(cleaned) >= 2:
                names.add(cleaned)
    return tuple(sorted(names, key=len, reverse=True))


def _name_pattern(name: str) -> re.Pattern[str]:
    escaped = re.escape(name)
    if name.isascii():
        return re.compile(rf"\b{escaped}\b", re.IGNORECASE)
    return re.compile(escaped)


def scrub_unconfirmed_names(text: str, forbidden_names: Iterable[str]) -> tuple[str, int]:
    """自由文から未確認組織名を ``MASK_PLACEHOLDER`` へ置換し、(結果, 置換件数) を返す。"""
    if not text:
        return text, 0
    out = text
    total = 0
    for name in forbidden_names:
        if not name or len(name) < 2:
            continue
        out, n = _name_pattern(name).subn(MASK_PLACEHOLDER, out)
        total += n
    return out, total


def is_unresolved_victim_incident(
    category: str,
    victims: Sequence[VictimConfirmation],
) -> bool:
    """被害事案カテゴリで確定被害レコードが 0 件なら True (fail-closed で非公開)。"""
    if str(category or "").strip().lower() not in VICTIM_INCIDENT_CATEGORIES:
        return False
    if not victims:
        return True
    return not any(str(v.confirmation or "").strip().lower() == "confirmed" for v in victims)


def evaluate_public_entry(
    *,
    category: str,
    source_types: Sequence[str],
    victims: Sequence[VictimConfirmation],
    text_fields: Mapping[str, str],
    public_suppressed: bool = False,
    drop_if_masked: bool = False,
) -> PublicSafetyDecision:
    """公開面 1 エントリに対する fail-closed 総合判定を行う。"""
    if public_suppressed:
        return PublicSafetyDecision(allowed=False, reason="public_suppressed", sanitized_fields={})
    if is_grok_only_sources(source_types):
        return PublicSafetyDecision(allowed=False, reason="grok_only_sources", sanitized_fields={})
    if is_unresolved_victim_incident(category, victims):
        return PublicSafetyDecision(
            allowed=False, reason="unresolved_victim_incident", sanitized_fields={}
        )

    forbidden = unconfirmed_victim_names(victims)
    sanitized: dict[str, str] = {}
    masked_total = 0
    for key, val in text_fields.items():
        cleaned, cnt = scrub_unconfirmed_names(val or "", forbidden)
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
    "evaluate_public_entry",
    "is_grok_only_sources",
    "is_public_suppressed",
    "is_unresolved_victim_incident",
    "scrub_unconfirmed_names",
    "unconfirmed_victim_names",
]
