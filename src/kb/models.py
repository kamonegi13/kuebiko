"""ローカル KB 統一解決層のコアデータ型 (KB-1-05 / C2・C3・C4)。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

EntityKind = Literal["organization", "government", "vendor", "product"]
ResolutionKind = Literal["entity", "country_only", "ambiguous", "miss"]
ConfidenceLevel = Literal["high", "medium", "low"]


@dataclass(frozen=True)
class KBEntityRecord:
    """1 ソース (Tier A または Tier B) 由来の生エンティティ行。"""

    entity_id: str
    cluster_id: str
    entity_kind: EntityKind
    canonical_name: str
    canonical_name_ja: str | None = None
    canonical_name_en: str | None = None
    country_iso: str | None = None
    sector_canonical: str | None = None
    nisc_sector: str | None = None
    is_critical_infra: bool = False
    is_systemic_node: bool = False
    nta_corp_number: str | None = None
    hq_lat: float | None = None
    hq_lon: float | None = None
    cve_count: int = 0
    source: str = ""
    source_priority: int = 50
    website_hosts: tuple[str, ...] = ()
    website_reg_domains: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class MergedEntity:
    """項目別優先マージ (per-field merge) 済みの統合エンティティ (C2)。"""

    cluster_id: str
    entity_ids: tuple[str, ...]
    entity_kind: EntityKind
    canonical_name: str
    canonical_name_ja: str | None
    canonical_name_en: str | None
    country_iso: str | None
    sector_canonical: str | None
    nisc_sector: str | None
    is_critical_infra: bool
    is_systemic_node: bool
    website_hosts: tuple[str, ...]
    website_reg_domains: tuple[str, ...]
    aliases: tuple[str, ...]
    hq_lat: float | None
    hq_lon: float | None
    field_sources: Mapping[str, str] = field(default_factory=dict)
    sources: frozenset[str] = field(default_factory=frozenset)

    @property
    def is_local_override_only(self) -> bool:
        return self.sources == frozenset({"local_override"})

    @property
    def has_local_override(self) -> bool:
        return "local_override" in self.sources


@dataclass(frozen=True)
class ResolutionContext:
    """記事文脈ヒント (ドメイン・都市/都道府県・記事中明示国)。"""

    domains_in_article: tuple[str, ...] = ()
    cities_in_article: tuple[str, ...] = ()
    jp_pref_codes: frozenset[str] = field(default_factory=frozenset)
    article_countries: frozenset[str] = field(default_factory=frozenset)
    allow_local_override: bool = True


@dataclass(frozen=True)
class KBResolution:
    """組織/製品/ドメイン解決の結果 (entity と country_only を厳格分離、C4)。"""

    query: str
    norm_key: str
    kind: ResolutionKind
    entity: MergedEntity | None = None
    country_only_iso: str | None = None
    matched_via: str = "none"
    confidence: ConfidenceLevel = "low"
    corroboration: tuple[str, ...] = ()
    snapshot_id: str = ""
    is_local_subsidiary: bool = False
    subsidiary_country_iso: str | None = None

    @property
    def effective_country_iso(self) -> str | None:
        if self.is_local_subsidiary and self.subsidiary_country_iso:
            return self.subsidiary_country_iso
        if self.kind == "country_only":
            return self.country_only_iso
        if self.kind == "entity" and self.entity is not None:
            return self.entity.country_iso
        return None


@dataclass(frozen=True)
class PlaceResolution:
    """都市・州/県 → 国コード・座標の決定論逆引き結果 (H8)。"""

    query: str
    country_iso: str | None
    lat: float | None = None
    lon: float | None = None
    precision: Literal["city", "admin1", "none"] = "none"
    confidence: ConfidenceLevel = "low"
    abstain_reason: str = ""
