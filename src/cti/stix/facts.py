"""STIX にする記事の事実 (ArticleFacts) を、DB の行 / 配信メッセージから作る (2026-09-27)。

- ``facts_from_db``: 記事ページの「STIX を書き出す」(保存済みの entity・主題判定を使う)
- ``facts_from_briefing``: Discord 投稿への添付 (取込の途中、メッセージの metadata を使う)

P4-10a-W1:
- ``articles.ioc_curation_ver >= 1`` (審査済) の記事は、保存済み ``article_entities`` の
  ``ioc_*`` のみを唯一の正本とし、0 件でも生本文からの再抽出を行わない (DROP 復活防止)。
- ``ioc_curation_ver == 0`` (旧行) は後方互換のため本文フォールバックを維持しつつ、
  決定論フィルタ (構文/TLD/出典/被害ドメイン) を通す。TTP / CVE は従来通り維持する。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from src.cti.ioc_extractor import ExtractedIocs, extract_iocs, is_valid_ioc_domain
from src.cti.ioc_source_filter import is_source_reference
from src.cti.ioc_victim_filter import is_victim_own_host
from src.cti.stix.article import ArticleFacts
from src.cti.stix.core import to_ts

if TYPE_CHECKING:
    from src.cti.actor_normalizer import ActorAliasRegistry
    from src.storage.run_history import RunHistoryRepository
    from src.tools.discord_publisher import BriefingMessage

#: ExtractedIocs の欄 → objects._IOC_PATTERN の種別
_IOC_FIELDS = (
    ("ipv4", "ipv4"),
    ("ipv6", "ipv6"),
    ("domains", "domain"),
    ("urls", "url"),
    ("md5", "md5"),
    ("sha1", "sha1"),
    ("sha256", "sha256"),
)

#: article_entities.entity_type → STIX IOC 種別 (文字列再抽出禁止・型直結、P4-10a-W1)
_ENTITY_TO_STIX_IOC: dict[str, str] = {
    "ioc_ip": "ipv4",
    "ioc_domain": "domain",
    "ioc_url": "url",
    "ioc_md5": "md5",
    "ioc_sha1": "sha1",
    "ioc_sha256": "sha256",
}


def iocs_of(extracted: ExtractedIocs) -> tuple[tuple[str, str], ...]:
    """ExtractedIocs → ((種別, 値), ...)。重複は落とす。"""
    out: dict[tuple[str, str], None] = {}
    for attr, kind in _IOC_FIELDS:
        for v in getattr(extracted, attr):
            out[(kind, str(v))] = None
    return tuple(out)


def iocs_from_entities(ents: Mapping[str, Mapping[str, int]]) -> tuple[tuple[str, str], ...]:
    """保存済み ``article_entities`` の ``ioc_*`` を再抽出せず型直結で STIX IOC 化する。"""
    out: dict[tuple[str, str], None] = {}
    for etype, stix_kind in _ENTITY_TO_STIX_IOC.items():
        for v in sorted(ents.get(etype, {})):
            val = str(v).strip()
            if not val:
                continue
            kind = "ipv6" if etype == "ioc_ip" and ":" in val else stix_kind
            out[(kind, val)] = None
    return tuple(out)


def _filter_legacy_stix_iocs(
    items: tuple[tuple[str, str], ...],
    *,
    article_url: str,
    victim_orgs: list[str],
    context_texts: tuple[str | None, ...],
) -> tuple[tuple[str, str], ...]:
    """旧行 (``ioc_curation_ver == 0``) 向けの決定論フィルタ (非 TLD・出典・被害ドメイン除去)。"""
    from src.kb.stage1_consumers import resolver_for_domain_filter

    kb = resolver_for_domain_filter() if victim_orgs else None
    out: dict[tuple[str, str], None] = {}
    for kind, val in items:
        if kind == "domain" and not is_valid_ioc_domain(val):
            continue
        if kind in ("domain", "url"):
            if is_source_reference(val, article_url=article_url or None):
                continue
            if victim_orgs and is_victim_own_host(
                val, victim_orgs=victim_orgs, context_texts=context_texts, kb=kb
            ):
                continue
        out[(kind, val)] = None
    return tuple(out)


def _split(csv: str | None) -> tuple[str, ...]:
    return tuple(s.strip() for s in (csv or "").split(",") if s.strip())


def _values(ents: Mapping[str, Mapping[str, int]], entity_type: str) -> tuple[str, ...]:
    return tuple(sorted(ents.get(entity_type, {})))


def facts_from_db(repo: RunHistoryRepository, article_id: str) -> ArticleFacts | None:
    """保存済みの記事と entity から ArticleFacts を作る (記事が無ければ None)。"""
    a = repo.get_article(article_id)
    if a is None:
        return None
    ents = repo.count_entities_for_articles([article_id])
    body = repo.get_article_body(article_id) or ""
    victim_orgs = _values(ents, "victim_org")
    # TTP / CVE は従来通り保存済み entity + 本文抽出の合算を維持 (M2: 欠落防止)
    body_extracted = extract_iocs("\n".join([a.title or "", body]), source_url=a.url or "")
    ttps = sorted({*_values(ents, "ttp"), *body_extracted.mitre_techniques})
    cves = sorted({*_values(ents, "cve"), *body_extracted.cves})

    entity_iocs = iocs_from_entities(ents)
    if getattr(a, "ioc_curation_ver", 0) >= 1:
        # 審査済記事: 保存済み ioc_* のみを唯一の正本とし、0 件でも生本文へ戻さない (M1)
        stix_iocs = entity_iocs
    else:
        # 未審査旧行: 互換フォールバックしつつ決定論フィルタを通す
        merged = tuple(dict.fromkeys((*entity_iocs, *iocs_of(body_extracted))))
        stix_iocs = _filter_legacy_stix_iocs(
            merged,
            article_url=a.url or "",
            victim_orgs=list(victim_orgs),
            context_texts=(a.title, a.summary),
        )
    return ArticleFacts(
        article_id=article_id,
        title=a.title or "",
        url=a.url or "",
        feed_title=a.feed_title or "",
        summary=a.summary or "",
        created=to_ts(a.created_at),
        published=to_ts(a.published_at),
        importance=a.importance or "",
        category=a.category or "",
        pir_ids=_values(ents, "pir"),
        subject_actor_ids=_split(a.subject_actor_ids),
        subject_source=a.subject_actor_source or "",
        subject_confidence=a.subject_actor_confidence or "",
        mentioned_actor_ids=_values(ents, "actor"),
        malware=_values(ents, "malware_family"),
        tools=_values(ents, "tool"),
        ttps=tuple(ttps),
        cves=tuple(cves),
        iocs=stix_iocs,
        victim_orgs=victim_orgs,
        victim_country_iso=(a.victim_country_iso or "").strip(),
        victim_sector=a.victim_sector_canonical or "",
        intent=a.socio_political_intent or "",
        intent_confidence=a.intent_confidence or "",
    )


def _meta_str(meta: Mapping[str, Any], key: str) -> str:
    v = meta.get(key)
    return v if isinstance(v, str) else ""


def _meta_list(meta: Mapping[str, Any], key: str) -> tuple[str, ...]:
    v = meta.get(key)
    if isinstance(v, str):
        return _split(v)
    if isinstance(v, (list, tuple)):
        return tuple(str(x) for x in v if str(x).strip())
    return ()


def _subject_of(
    msg: BriefingMessage, mentioned: tuple[str, ...], registry: ActorAliasRegistry
) -> tuple[tuple[str, ...], str, str]:
    """投稿の時点ではまだ保存されていない主題を、保存時と同じ判定点で求める。"""
    from src.cti.subject_actor import determine_subject_actors

    meta = msg.metadata
    rf_raw = meta.get("routing_flags")
    rf = rf_raw if isinstance(rf_raw, dict) else {}
    subj = determine_subject_actors(
        titles=(msg.title or "", _meta_str(meta, "original_title")),
        detected_actor_ids=mentioned,
        llm_primary_actor_id=str(rf.get("primary_actor_id") or ""),
        llm_confidence=str(rf.get("confidence") or "low"),
        category=msg.category,
        registry=registry,
    )
    return subj.ids, subj.source, subj.confidence or ""


def facts_from_briefing(
    msg: BriefingMessage,
    extracted: ExtractedIocs,
    *,
    article_id: str,
    registry: ActorAliasRegistry,
    mentioned_actor_ids: tuple[str, ...] | None = None,
) -> ArticleFacts:
    """配信メッセージ (取込の途中) から ArticleFacts を作る。

    ``mentioned_actor_ids`` を渡さなければ metadata の detected_actor_ids を言及とする。
    """
    from src.pipeline.persistence import persisted_entities

    meta = msg.metadata
    source = msg.sources[0] if msg.sources else None
    mentioned = (
        mentioned_actor_ids
        if mentioned_actor_ids is not None
        else _meta_list(meta, "detected_actor_ids")
    )
    subject_ids, subject_source, subject_conf = _subject_of(msg, mentioned, registry)
    tools, malware, victim_orgs = persisted_entities(
        meta,
        _meta_str(meta, "article_type"),
        category=str(msg.category or ""),
    )
    source_ts = (
        to_ts(getattr(source, "published", None)) or to_ts(getattr(source, "published_at", None))
        if source is not None
        else None
    )
    published = (
        source_ts or to_ts(_meta_str(meta, "published_at")) or to_ts(_meta_str(meta, "published"))
    )
    created = to_ts(_meta_str(meta, "created_at")) or published
    return ArticleFacts(
        article_id=article_id,
        title=msg.title,
        url=str(source.url) if source is not None else "",
        feed_title=str(source.title) if source is not None else "",
        summary=msg.summary or msg.bluf or "",
        created=created,
        published=published or created,
        importance=str(msg.importance or ""),
        category=str(msg.category or ""),
        pir_ids=_meta_list(meta, "pir_ids"),
        subject_actor_ids=subject_ids,
        subject_source=subject_source,
        subject_confidence=subject_conf,
        mentioned_actor_ids=mentioned,
        malware=tuple(sorted(malware)),
        tools=tuple(sorted(tools)),
        ttps=tuple(extracted.mitre_techniques),
        cves=tuple(extracted.cves),
        iocs=iocs_of(extracted),
        victim_orgs=tuple(sorted(victim_orgs)),
        victim_country_iso=_meta_str(meta, "victim_country_iso"),
        victim_sector=_meta_str(meta, "victim_sector_canonical"),
        intent=_meta_str(meta, "socio_political_intent"),
        intent_confidence=_meta_str(meta, "intent_confidence"),
    )
