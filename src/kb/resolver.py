"""ローカル KB 統一解決器 (`KnowledgeResolver` / KB-1-05)。

設計契約:
- C2: `same_as` クラスタ単位の項目別優先マージ (per-field merge)。
- C3: `same_entity()` (同一クラスタかつ双方 entity/high のみ) と
  `related_org()` (1 ホップ subsidiary_of / renamed_to のみ、非推移) を厳格分離。
- C4 / H-C / C-A / M-d:
  - 全層 `homonym_risk` ガード (Tier A でも単独解決禁止)。
  - `legal_form` 単独は entity `high` にしない (法域一致時の `country_only` のみ)。
  - 日本法人格 × 非 JP 候補 (例 `グーグル合同会社`) は現地法人 `country_only='JP'`。
  - `distinctive_name` は法人格・現地法人語除去後の `norm_key` で計測。
  - 複数クラスタで絞れないが全候補が同一国に一致する場合は `country_only` を返す。
  - Tier C (Cold NTA) は Tier A/B 未ヒット時かつ (日本法人格 OR 記事都道府県が `pref_codes` と交差)
    のときのみ `country_only='JP'` を返す。
- H8: `resolve_place` は国名衝突語 (`Georgia` 等) を遮断し、1 国一意かつ他国非共起かつ
  人口 10 万以上 (または JP) のみ `high` で返す。
"""

from __future__ import annotations

import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Literal, cast

import yaml

from src.cti.admin1_normalizer import normalize_admin1_key
from src.kb.collision import (
    detect_local_subsidiary,
    is_distinctive_name,
    is_homonym_risk,
    is_too_short_or_stopword,
)
from src.kb.models import (
    EntityKind,
    KBEntityRecord,
    KBResolution,
    MergedEntity,
    PlaceResolution,
    ResolutionContext,
)
from src.kb.normalize import (
    detect_legal_form_jurisdiction,
    extract_host_and_reg_domain,
    has_japanese_legal_form,
    is_full_host_only,
    org_match_key,
)
from src.kb.nta_store import DEFAULT_NTA_SQLITE_PATH, NTAStore
from src.kb.store import KBStore
from src.tools import env

_ORG_KINDS: frozenset[EntityKind] = frozenset({"organization", "government", "vendor"})
_PROD_KINDS: frozenset[EntityKind] = frozenset({"product"})
_CURATED_SOURCES: frozenset[str] = frozenset({"local_override", "jp_ci_roster", "curated_vendor"})
_RELATED_TYPES: frozenset[str] = frozenset({"subsidiary_of", "renamed_to"})
_PLACE_MIN_POP = 100_000
_COUNTRIES_YAML = Path(__file__).resolve().parents[2] / "config" / "cti" / "countries.yaml"


@lru_cache(maxsize=1)
def _country_collision_names() -> frozenset[str]:
    """countries.yaml の全 canonical/display/alias 小文字集合 (H8: Georgia 等の国名衝突遮断)。"""
    try:
        raw = yaml.safe_load(_COUNTRIES_YAML.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return frozenset()
    out: set[str] = set()
    canon = raw.get("canonical") if isinstance(raw, dict) else {}
    for iso, body in (canon or {}).items():
        out.add(str(iso).strip().lower())
        if isinstance(body, dict):
            disp = str(body.get("display") or "").strip().lower()
            if disp:
                out.add(disp)
            for a in body.get("aliases") or []:
                s = str(a).strip().lower()
                if s:
                    out.add(s)
    return frozenset(out)


def merge_cluster_records(cluster_id: str, records: list[KBEntityRecord]) -> MergedEntity:
    """同一クラスタの複数ソース行を項目別優先マージする (C2: 優先順は source_priority 昇順)。"""
    ordered = sorted(records, key=lambda r: (r.source_priority, r.entity_id))
    primary = ordered[0]
    field_sources: dict[str, str] = {}

    def _pick(attr: str) -> str | None:
        for r in ordered:
            val = getattr(r, attr)
            if val:
                field_sources[attr] = r.source
                return str(val)
        return None

    # is_critical_infra / is_systemic_node / nisc_sector は jp_ci_roster のみが権威 (H9)
    roster = next((r for r in ordered if r.source == "jp_ci_roster"), None)
    is_ci = bool(roster is not None and roster.is_critical_infra)
    is_sys = bool(roster is not None and roster.is_systemic_node)
    nisc_sec = roster.nisc_sector if roster is not None else None
    if roster is not None:
        field_sources["is_critical_infra"] = "jp_ci_roster"

    hq_lat: float | None = None
    hq_lon: float | None = None
    for r in ordered:
        if r.hq_lat is not None and r.hq_lon is not None:
            hq_lat, hq_lon = r.hq_lat, r.hq_lon
            field_sources["hq"] = r.source
            break

    hosts = tuple(sorted({h for r in ordered for h in r.website_hosts}))
    regs = tuple(sorted({d for r in ordered for d in r.website_reg_domains}))
    aliases = tuple(sorted({a for r in ordered for a in (r.canonical_name, *r.aliases) if a}))

    ekind: EntityKind = primary.entity_kind
    if any(r.entity_kind == "government" for r in ordered):
        ekind = "government"
    elif any(r.entity_kind == "vendor" for r in ordered) and all(
        r.entity_kind in ("vendor", "organization") for r in ordered
    ):
        # vendor + wikidata organization は vendor 種別を保持して consumer #6 に使えるようにする
        ekind = "vendor" if any(r.source == "curated_vendor" for r in ordered) else ekind

    return MergedEntity(
        cluster_id=cluster_id,
        entity_ids=tuple(r.entity_id for r in ordered),
        entity_kind=ekind,
        canonical_name=_pick("canonical_name") or primary.canonical_name,
        canonical_name_ja=_pick("canonical_name_ja"),
        canonical_name_en=_pick("canonical_name_en"),
        country_iso=_pick("country_iso"),
        sector_canonical=_pick("sector_canonical"),
        nisc_sector=nisc_sec,
        is_critical_infra=is_ci,
        is_systemic_node=is_sys,
        website_hosts=hosts,
        website_reg_domains=regs,
        aliases=aliases,
        hq_lat=hq_lat,
        hq_lon=hq_lon,
        field_sources=field_sources,
        sources=frozenset(r.source for r in ordered if r.source),
    )


_DOMAIN_LIKE_RE = re.compile(
    r"^(?:https?://)?[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\.[a-z]{2,6}(?:/.*)?$",
    re.IGNORECASE,
)
_DOMAIN_SIMPLE_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\."
    r"(?:com|org|net|gov|edu|io|co|ai|jp|uk|sg|de|fr|au|ca|kr|tw|hk|cn|eu|us|ch|nl|se|"
    r"no|dk|fi|es|it|br|in|mx|ru|ua|il|za|nz|id|my|th|vn|ph|tr|pl|cz|at|be|ie|pt|gr|ro|hu|cl|ar|pe)$",
    re.IGNORECASE,
)
_SUBSIDIARY_SUFFIX_RE = re.compile(
    r"(?:\s+(?:japan|uk|u\.k\.|united\s+kingdom|singapore|netherlands|germany|france|"
    r"australia|canada|india|china|hong\s+kong|korea|taiwan)(?:\s+(?:k\.?k\.?|g\.?k\.?|inc\.?|"
    r"ltd\.?|llc|co\.?,?\s*ltd\.?|pte\.?\s*ltd\.?|corp\.?))?$"
    r"|\(\s*(?:japan|uk|united\s+kingdom|singapore|netherlands|germany|france|"
    r"australia|canada|india|china|hong\s+kong|korea|taiwan)\s*\)$"
    r"|ジャパン$|日本法人$)",
    re.IGNORECASE,
)


def _looks_like_domain_query(raw: str) -> bool:
    s = raw.strip()
    if not s or " " in s or "\t" in s:
        return False
    return bool(_DOMAIN_LIKE_RE.match(s) or _DOMAIN_SIMPLE_RE.match(s))


def _is_country_specific_subsidiary_entity(ent: MergedEntity) -> bool:
    if "jp_ci_roster" in ent.sources:
        return False
    for nm in (ent.canonical_name_en, ent.canonical_name_ja, ent.canonical_name):
        if nm and _SUBSIDIARY_SUFFIX_RE.search(nm.strip()):
            return True
    return False


def _article_domain_matches(entity: MergedEntity, domains: tuple[str, ...]) -> bool:
    if not domains or (not entity.website_hosts and not entity.website_reg_domains):
        return False
    host_set = set(entity.website_hosts)
    reg_set = set(entity.website_reg_domains)
    for raw in domains:
        parsed = extract_host_and_reg_domain(raw)
        if parsed is None or parsed[2]:
            continue
        fhost, rdom, _ = parsed
        if fhost in host_set:
            return True
        if not is_full_host_only(fhost) and rdom in reg_set:
            return True
    return False


class KnowledgeResolver:
    """Stage 1 / Stage 2 共通の決定論エンティティ・地名・ドメイン解決器。"""

    def __init__(
        self,
        store: KBStore,
        nta_store: NTAStore | None = None,
        *,
        homonyms: frozenset[str] | None = None,
    ) -> None:
        self._store = store
        self._nta = nta_store
        self._homonyms = homonyms

    @property
    def snapshot_id(self) -> str:
        return self._store.snapshot_id

    def _ctx_city_countries(self, ctx: ResolutionContext) -> set[str]:
        isos: set[str] = set()
        for city in ctx.cities_in_article:
            pr = self.resolve_place(city, article_countries=ctx.article_countries)
            if pr.confidence == "high" and pr.country_iso:
                isos.add(pr.country_iso)
        return isos

    def _nta_enabled(self) -> bool:
        if self._nta is None:
            return False
        mode = env.flag("KB_NTA_FALLBACK", "1").strip().lower()
        return mode in ("1", "shadow")

    def resolve_org(
        self,
        raw_name: str,
        *,
        ctx: ResolutionContext | None = None,
    ) -> KBResolution:
        """組織名を決定論で解決する (C2/C4/C-A/H-C/M-d 全規則準拠)。"""
        query = (raw_name or "").strip()
        context = ctx or ResolutionContext()
        nkey = org_match_key(query)
        snap_id = self.snapshot_id
        if not query or not nkey:
            return KBResolution(query=query, norm_key="", kind="miss", snapshot_id=snap_id)

        # ドメイン形式の被害組織入力 (例: globalair.com.sg) は TLD 剥がし誤爆を防ぎドメイン逆引きへ
        if _looks_like_domain_query(query):
            return self.resolve_domain(query, allow_local_override=context.allow_local_override)

        is_sub, sub_iso = detect_local_subsidiary(query)
        has_jp_lf = has_japanese_legal_form(query)
        _, lf_juris = detect_legal_form_jurisdiction(query)

        # Tier A + Tier B 並列検索 (product は除外)
        raw_hits = self._store.lookup_by_norm_key(
            nkey,
            allowed_kinds=_ORG_KINDS,
            allow_local_override=context.allow_local_override,
        )

        # 短語・停止語遮断 (Tier A 大文字完全一致略称例: JR / LG 等の例外のみ許容)
        if is_too_short_or_stopword(query, nkey):
            exact_tier_a = [
                (r, a)
                for r, a in raw_hits
                if r.source in _CURATED_SOURCES and query.isupper() and a == query
            ]
            if not exact_tier_a:
                return KBResolution(query=query, norm_key=nkey, kind="miss", snapshot_id=snap_id)
            raw_hits = exact_tier_a

        # クラスタ集約 + 項目別優先マージ
        cluster_ids = list(dict.fromkeys(r.cluster_id for r, _ in raw_hits))
        merged_clusters: list[MergedEntity] = []
        for cid in cluster_ids:
            all_recs = self._store.fetch_cluster_records(
                cid, allow_local_override=context.allow_local_override
            )
            if not all_recs:
                all_recs = [r for r, _ in raw_hits if r.cluster_id == cid]
            merged_clusters.append(merge_cluster_records(cid, all_recs))

        homonym = is_homonym_risk(nkey, homonyms=self._homonyms)
        city_isos = self._ctx_city_countries(context)

        # 素の親会社名クエリ (現地法人マーカなし・日本法人格なし) に対して、
        # 候補が国別現地法人 ("Eli Lilly Japan" / "HSBC Insurance (Singapore)" 等) なら除外する
        if not is_sub and not has_jp_lf and merged_clusters:
            q_cf = query.casefold()
            merged_clusters = [
                c
                for c in merged_clusters
                if not _is_country_specific_subsidiary_entity(c)
                or q_cf
                in {
                    n.casefold()
                    for n in (c.canonical_name, c.canonical_name_ja, c.canonical_name_en)
                    if n
                }
            ]

        # 候補 0 件 → Tier C (Cold NTA) フォールバック判定
        if not merged_clusters:
            return self._try_tier_c_nta(
                query=query,
                nkey=nkey,
                has_jp_lf=has_jp_lf,
                ctx=context,
                snap_id=snap_id,
                is_sub=is_sub,
                sub_iso=sub_iso,
            )

        # 候補 2 件以上かつ homonym 非該当: 正規名完全一致が 1 クラスタのみなら絞り込む
        # (例: "Microsoft" が現地法人に、"ANAホールディングス" が "ANA" に埋もれない)
        if len(merged_clusters) > 1 and not homonym:
            q_cf = query.casefold()
            exact_hits = [
                c
                for c in merged_clusters
                if q_cf
                in {
                    n.casefold()
                    for n in (c.canonical_name, c.canonical_name_ja, c.canonical_name_en)
                    if n
                }
            ]
            if len(exact_hits) == 1:
                merged_clusters = exact_hits

        # 候補 1 クラスタ
        if len(merged_clusters) == 1:
            cand = merged_clusters[0]
            # H-C: 日本法人格が付いた外資候補 (グーグル合同会社 等) は現地法人 JP 扱い
            if has_jp_lf and cand.country_iso and cand.country_iso != "JP":
                return KBResolution(
                    query=query,
                    norm_key=nkey,
                    kind="country_only",
                    entity=None,
                    country_only_iso="JP",
                    matched_via="jp_legal_form_subsidiary",
                    confidence="high",
                    corroboration=("jp_legal_form",),
                    snapshot_id=snap_id,
                    is_local_subsidiary=True,
                    subsidiary_country_iso="JP",
                )

            corrob: list[str] = []
            if _article_domain_matches(cand, context.domains_in_article):
                corrob.append("domain")
            if cand.country_iso and cand.country_iso in city_isos:
                corrob.append("city_match")

            # C4: homonym_risk は Tier A でもドメイン/都市の裏付けが無ければ必ず棄権
            if homonym and not corrob:
                return KBResolution(
                    query=query,
                    norm_key=nkey,
                    kind="ambiguous",
                    entity=None,
                    matched_via="homonym_guard",
                    confidence="low",
                    snapshot_id=snap_id,
                    is_local_subsidiary=is_sub,
                    subsidiary_country_iso=sub_iso,
                )

            if not homonym and (cand.sources & _CURATED_SOURCES):
                corrob.append("curated")
            if not homonym and is_distinctive_name(query, nkey):
                corrob.append("distinctive_name")

            if corrob:
                return KBResolution(
                    query=query,
                    norm_key=nkey,
                    kind="entity",
                    entity=cand,
                    matched_via="norm_key",
                    confidence="high",
                    corroboration=tuple(corrob),
                    snapshot_id=snap_id,
                    is_local_subsidiary=is_sub,
                    subsidiary_country_iso=sub_iso,
                )

            # H-C: 上記裏付けなしでも、単一法域の法人格が候補国と一致するときのみ country_only
            if len(lf_juris) == 1 and cand.country_iso in lf_juris:
                return KBResolution(
                    query=query,
                    norm_key=nkey,
                    kind="country_only",
                    entity=None,
                    country_only_iso=cand.country_iso,
                    matched_via="legal_form_country_only",
                    confidence="high",
                    corroboration=("legal_form_jurisdiction",),
                    snapshot_id=snap_id,
                    is_local_subsidiary=is_sub,
                    subsidiary_country_iso=sub_iso,
                )

            return KBResolution(
                query=query,
                norm_key=nkey,
                kind="entity",
                entity=cand,
                matched_via="norm_key",
                confidence="medium",
                corroboration=(),
                snapshot_id=snap_id,
                is_local_subsidiary=is_sub,
                subsidiary_country_iso=sub_iso,
            )

        # 候補 2 クラスタ以上: 文脈で 1 クラスタに絞れるか試す
        narrowed = self._narrow_multi_clusters(
            merged_clusters,
            ctx=context,
            city_isos=city_isos,
            has_jp_lf=has_jp_lf,
        )
        if narrowed is not None:
            cand, reason = narrowed
            # H-C: 日本法人格による絞り込みは国確認 (country_only) に留め、entity 同一性には使わない
            if reason == "jp_legal_form" and not homonym and cand.country_iso == "JP":
                return KBResolution(
                    query=query,
                    norm_key=nkey,
                    kind="country_only",
                    entity=None,
                    country_only_iso="JP",
                    matched_via="jp_legal_form_country_only",
                    confidence="high",
                    corroboration=("jp_legal_form",),
                    snapshot_id=snap_id,
                    is_local_subsidiary=True,
                    subsidiary_country_iso="JP",
                )
            return KBResolution(
                query=query,
                norm_key=nkey,
                kind="entity",
                entity=cand,
                matched_via=reason,
                confidence="medium",
                corroboration=(reason,),
                snapshot_id=snap_id,
                is_local_subsidiary=is_sub,
                subsidiary_country_iso=sub_iso,
            )

        # C-A: 絞れないが全候補クラスタが同一の非 NULL 国に一致 (例 府中市/伊達市) → country_only
        isos = {c.country_iso for c in merged_clusters}
        if len(isos) == 1 and None not in isos and not homonym:
            sole_iso = next(iter(isos))
            assert sole_iso is not None
            return KBResolution(
                query=query,
                norm_key=nkey,
                kind="country_only",
                entity=None,
                country_only_iso=sole_iso,
                matched_via="multi_cluster_same_country",
                confidence="high",
                corroboration=("unanimous_country",),
                snapshot_id=snap_id,
                is_local_subsidiary=is_sub,
                subsidiary_country_iso=sub_iso,
            )

        return KBResolution(
            query=query,
            norm_key=nkey,
            kind="ambiguous",
            entity=None,
            matched_via="multi_cluster_conflict",
            confidence="low",
            snapshot_id=snap_id,
            is_local_subsidiary=is_sub,
            subsidiary_country_iso=sub_iso,
        )

    def _narrow_multi_clusters(
        self,
        clusters: list[MergedEntity],
        *,
        ctx: ResolutionContext,
        city_isos: set[str],
        has_jp_lf: bool,
    ) -> tuple[MergedEntity, str] | None:
        dom_hits = [c for c in clusters if _article_domain_matches(c, ctx.domains_in_article)]
        if len(dom_hits) == 1:
            return dom_hits[0], "domain"
        if city_isos:
            city_hits = [c for c in clusters if c.country_iso in city_isos]
            if len(city_hits) == 1:
                return city_hits[0], "city_match"
        if has_jp_lf:
            jp_hits = [c for c in clusters if c.country_iso == "JP"]
            if len(jp_hits) == 1:
                return jp_hits[0], "jp_legal_form"
        return None

    def _try_tier_c_nta(
        self,
        *,
        query: str,
        nkey: str,
        has_jp_lf: bool,
        ctx: ResolutionContext,
        snap_id: str,
        is_sub: bool,
        sub_iso: str | None,
    ) -> KBResolution:
        if not self._nta_enabled() or self._nta is None:
            return KBResolution(query=query, norm_key=nkey, kind="miss", snapshot_id=snap_id)
        if not has_jp_lf and not ctx.jp_pref_codes:
            return KBResolution(query=query, norm_key=nkey, kind="miss", snapshot_id=snap_id)
        hit = self._nta.lookup(nkey, already_normalized=True)
        if hit is None:
            return KBResolution(query=query, norm_key=nkey, kind="miss", snapshot_id=snap_id)
        # M-d: 法人格ではなく地名共起トリガのときは、記事都道府県が pref_codes と交差する必須
        if not has_jp_lf and not (ctx.jp_pref_codes & hit.pref_codes):
            return KBResolution(query=query, norm_key=nkey, kind="miss", snapshot_id=snap_id)
        reason = "nta_jp_legal_form" if has_jp_lf else "nta_pref_cooccur"
        return KBResolution(
            query=query,
            norm_key=nkey,
            kind="country_only",
            entity=None,
            country_only_iso="JP",
            matched_via="nta_country_only",
            confidence="high",
            corroboration=(reason,),
            snapshot_id=snap_id,
            is_local_subsidiary=is_sub,
            subsidiary_country_iso=sub_iso,
        )

    def resolve_product(self, raw_name: str) -> KBResolution:
        """製品名のみを解決する (`entity_kind='product'` 限定、組織との衝突分離)。"""
        query = (raw_name or "").strip()
        nkey = org_match_key(query)
        snap_id = self.snapshot_id
        if not query or not nkey or is_too_short_or_stopword(query, nkey):
            return KBResolution(query=query, norm_key=nkey, kind="miss", snapshot_id=snap_id)
        hits = self._store.lookup_by_norm_key(
            nkey, allowed_kinds=_PROD_KINDS, allow_local_override=False
        )
        cids = list(dict.fromkeys(r.cluster_id for r, _ in hits))
        if len(cids) != 1:
            return KBResolution(
                query=query,
                norm_key=nkey,
                kind="ambiguous" if len(cids) > 1 else "miss",
                snapshot_id=snap_id,
            )
        recs = [r for r, _ in hits if r.cluster_id == cids[0]]
        return KBResolution(
            query=query,
            norm_key=nkey,
            kind="entity",
            entity=merge_cluster_records(cids[0], recs),
            matched_via="product_norm_key",
            confidence="high",
            corroboration=("nvd_product",),
            snapshot_id=snap_id,
        )

    def vendor_cluster_for_product(self, product_name: str) -> str | None:
        """製品名から提供元ベンダーの ``cluster_id`` を返す (H7 ベンダーノイズ除去用)。"""
        pres = self.resolve_product(product_name)
        if pres.kind != "entity" or pres.entity is None:
            return None
        for eid in pres.entity.entity_ids:
            parts = eid.split(":")
            if len(parts) >= 3 and parts[0] == "prod":
                v_recs = self._store.lookup_by_norm_key(
                    parts[1], allowed_kinds=_ORG_KINDS, allow_local_override=False
                )
                cids = list(dict.fromkeys(r.cluster_id for r, _ in v_recs))
                if len(cids) == 1:
                    return cids[0]
        return None

    def resolve_domain(
        self,
        raw_url_or_host: str,
        *,
        allow_local_override: bool = True,
    ) -> KBResolution:
        """公式ドメインから組織を逆引きする (H6: 共有ホスト除外・完全一致・共有棄権)。"""
        query = (raw_url_or_host or "").strip()
        snap_id = self.snapshot_id
        parsed = extract_host_and_reg_domain(query)
        if parsed is None or parsed[2]:
            return KBResolution(query=query, norm_key="", kind="miss", snapshot_id=snap_id)
        full_host, reg_domain, _ = parsed
        recs = self._store.lookup_by_domain(
            full_host,
            reg_domain,
            full_host_only=is_full_host_only(full_host),
            allow_local_override=allow_local_override,
        )
        cids = list(dict.fromkeys(r.cluster_id for r in recs))
        if not cids:
            return KBResolution(query=query, norm_key=full_host, kind="miss", snapshot_id=snap_id)
        if len(cids) > 1:
            return KBResolution(
                query=query,
                norm_key=full_host,
                kind="ambiguous",
                matched_via="shared_domain",
                confidence="low",
                snapshot_id=snap_id,
            )
        all_recs = self._store.fetch_cluster_records(
            cids[0], allow_local_override=allow_local_override
        )
        merged = merge_cluster_records(cids[0], all_recs or recs)
        return KBResolution(
            query=query,
            norm_key=full_host,
            kind="entity",
            entity=merged,
            matched_via="domain",
            confidence="high",
            corroboration=("domain",),
            snapshot_id=snap_id,
        )

    def resolve_place(
        self,
        name: str,
        *,
        country_iso: str | None = None,
        article_countries: frozenset[str] = frozenset(),
    ) -> PlaceResolution:
        """都市/州・県 → 国コード・座標の安全逆引き (H8: 国名衝突遮断・1 国一意・他国非共起)。"""
        q = (name or "").strip()
        if not q:
            return PlaceResolution(query=q, country_iso=None, abstain_reason="empty")
        low = q.lower()
        if not country_iso and low in _country_collision_names():
            return PlaceResolution(
                query=q, country_iso=None, abstain_reason="country_name_collision"
            )

        # まず admin1 (都道府県/米国州等) → city の順で逆引き
        admin_key = normalize_admin1_key(q, country_iso)
        for table, key, prec in (
            ("geo_admin1", admin_key or low, "admin1"),
            ("geo_cities", low, "city"),
        ):
            rows = self._store.query_geo_place(
                cast(Literal["geo_cities", "geo_admin1"], table),
                key,
                country_iso=country_iso,
            )
            if not rows:
                continue
            distinct_isos = {r[0] for r in rows}
            if len(distinct_isos) != 1:
                continue
            sole_iso, lat, lon, pop = rows[0]
            if article_countries and (article_countries - {sole_iso}):
                return PlaceResolution(
                    query=q, country_iso=None, abstain_reason="article_country_conflict"
                )
            if country_iso is None and sole_iso != "JP" and pop < _PLACE_MIN_POP:
                return PlaceResolution(
                    query=q,
                    country_iso=sole_iso,
                    lat=lat,
                    lon=lon,
                    precision=cast(Literal["city", "admin1"], prec),
                    confidence="medium",
                    abstain_reason="low_population_unverified",
                )
            return PlaceResolution(
                query=q,
                country_iso=sole_iso,
                lat=lat,
                lon=lon,
                precision=cast(Literal["city", "admin1"], prec),
                confidence="high",
            )
        return PlaceResolution(query=q, country_iso=None, abstain_reason="miss")

    def same_entity(
        self,
        a: str,
        b: str,
        *,
        ctx: ResolutionContext | None = None,
    ) -> tuple[bool, str]:
        """2 表記が同一実体か判定 (C3: 双方 entity/high かつ同一 cluster_id のみ True)。"""
        ra = self.resolve_org(a, ctx=ctx)
        rb = self.resolve_org(b, ctx=ctx)
        if ra.kind != "entity" or rb.kind != "entity":
            return False, "not_entity"
        if ra.confidence != "high" or rb.confidence != "high":
            return False, "low_confidence"
        assert ra.entity is not None and rb.entity is not None
        if ra.entity.cluster_id == rb.entity.cluster_id:
            return True, "same_cluster"
        return False, "different_cluster"

    def related_org(
        self,
        a: str,
        b: str,
        *,
        ctx: ResolutionContext | None = None,
    ) -> tuple[bool, str]:
        """2 組織が 1 ホップの親子/改称関係にあるか判定 (C3: AliasMap 投入禁止・拒否緩和専用)。"""
        ra = self.resolve_org(a, ctx=ctx)
        rb = self.resolve_org(b, ctx=ctx)
        if ra.kind != "entity" or rb.kind != "entity":
            return False, "not_entity"
        if ra.confidence != "high" or rb.confidence != "high":
            return False, "low_confidence"
        assert ra.entity is not None and rb.entity is not None
        if ra.entity.cluster_id == rb.entity.cluster_id:
            return False, "same_cluster"
        rel = self._store.find_relation(ra.entity.cluster_id, rb.entity.cluster_id, _RELATED_TYPES)
        if rel is not None:
            return True, rel
        return False, "unrelated"

    def aliases_for(
        self,
        raw_name: str,
        *,
        ctx: ResolutionContext | None = None,
    ) -> tuple[str, ...]:
        """高信頼で解決された同一クラスタの全表記 (JA/EN/略称) を返す (related_org は含めない)。"""
        res = self.resolve_org(raw_name, ctx=ctx)
        if res.kind != "entity" or res.confidence != "high" or res.entity is None:
            return ()
        return res.entity.aliases

    def is_japan_entity(
        self,
        raw_name: str,
        *,
        ctx: ResolutionContext | None = None,
    ) -> bool:
        """組織名が高信頼で日本エンティティ (または country_only='JP') と確認できるか。"""
        res = self.resolve_org(raw_name, ctx=ctx)
        if res.confidence != "high":
            return False
        return res.effective_country_iso == "JP"


_DEFAULT_LOCK = threading.Lock()
_DEFAULT_RESOLVER: KnowledgeResolver | None = None


def get_default_resolver(*, reset: bool = False) -> KnowledgeResolver:
    """プロセス単位の遅延シングルトン KnowledgeResolver を返す (DI 境界用)。"""
    global _DEFAULT_RESOLVER
    with _DEFAULT_LOCK:
        if reset:
            _DEFAULT_RESOLVER = None
        if _DEFAULT_RESOLVER is not None:
            return _DEFAULT_RESOLVER
        readonly = env.flag("READ_ONLY", "0").strip().lower() in ("1", "true", "yes", "on")
        has_db = bool(env.flag("DATABASE_URL", "").strip())
        if has_db:
            from src.storage.db_backend import connect

            store = KBStore(
                db_connector=connect,
                dialect="postgres",
                allow_local_overrides=not readonly,
            )
        else:
            store = KBStore(
                db_connector=None,
                dialect="sqlite",
                allow_local_overrides=not readonly,
            )
        nta = None if readonly else NTAStore(DEFAULT_NTA_SQLITE_PATH)
        _DEFAULT_RESOLVER = KnowledgeResolver(store, nta_store=nta)
        return _DEFAULT_RESOLVER
