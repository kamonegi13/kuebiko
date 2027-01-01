"""``BriefingMessage`` から STIX 2.1 Bundle (bytes) を作る (Phase 4.5)。

Discord 投稿に STIX bundle を **添付** するための薄いラッパ。
``src/main.py`` の publish ループから呼ばれ、IOC / actor / technique が
1 件以上ある briefing にのみ bundle を作って返す (空 briefing は None)。

設計:
- ``BriefingMessage`` は ``iocs`` / ``mitre_techniques`` を **flat な文字列**
  で保持しているため、ここで再分類 (refang → 種別判定) して
  ``ExtractedIocs`` を再構築する。RSS 経路で既に extractor を通って
  いるが、Grok 経路では生 string しかないため統一的に再構築するのが楽。
- 既知アクターは ``BriefingMessage.metadata["detected_actor_ids"]`` (新規)
  に list[str] として保存する。``ActorAliasRegistry.by_id()`` で
  ``ActorAlias`` を引き戻す。

ファイル名は呼び出し側で組む (run_id / article_id / 重要度を入れたいため)。
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import TYPE_CHECKING

from src.cti.actor_normalizer import ActorAlias, ActorAliasRegistry
from src.cti.ioc_extractor import ExtractedIocs, classify_ioc_value, extract_iocs, refang
from src.cti.ioc_source_filter import is_source_reference
from src.cti.ioc_victim_filter import is_victim_own_host
from src.logging_config import get_logger

_CVE_RE = re.compile(r"CVE-(?:19|20)\d{2}-\d{4,7}", re.IGNORECASE)
_IPV6_FULL_RE = re.compile(
    r"^(?:[A-Fa-f0-9]{1,4}:){7}[A-Fa-f0-9]{1,4}$"
    r"|^(?:[A-Fa-f0-9]{1,4}:){1,7}:(?:[A-Fa-f0-9]{1,4}:){0,6}[A-Fa-f0-9]{1,4}$"
)

if TYPE_CHECKING:
    from src.tools.discord_publisher import BriefingMessage

_log = get_logger(__name__)

# Phase 5P: Discord 添付の安全マージン込みサイズ上限。
# Discord は 8MB / message が上限だが、multipart 境界・filename・JSON 文字列
# エスケープでサイズが膨らむため 6MB をハード上限とする。これを超える
# bundle は添付スキップし本文投稿だけ通す (graceful degradation)。
STIX_MAX_BYTES = 6 * 1024 * 1024


def briefing_to_stix_bytes(
    msg: BriefingMessage,
    *,
    registry: ActorAliasRegistry | None = None,
    description: str | None = None,
    policy: object | None = None,  # StixAttachPolicy (循環 import 回避で untyped)
    article_id: str = "",
) -> bytes | None:
    """``BriefingMessage`` から STIX 2.1 Bundle JSON を bytes で返す。

    Phase 5F: ``policy`` で添付条件を制御:
      - ``off``: 常に None
      - ``lenient``: 旧挙動 (IOC/actor/technique のいずれかがあれば添付)
      - ``strict`` (既定): 具体的 IOC ≥ 1 OR (actor ≥ 1 AND technique ≥ 1)。
        ``msg.metadata['grok_section_empty']=True`` の briefing は無条件 skip。
    """
    # 循環 import 回避のため遅延 import
    from src.config_loader import StixAttachPolicy

    p: StixAttachPolicy = policy if isinstance(policy, StixAttachPolicy) else StixAttachPolicy()
    if p.mode == "off":
        return None
    # 「該当なし」briefing は strict モードで無条件 skip (lenient では従来通り判定)
    if p.mode == "strict" and msg.metadata.get("grok_section_empty"):
        return None
    # Phase B-cal: 非サイバーカテゴリは cyber observable を持たないため STIX 添付対象外。
    # (strict の content 判定でも実質 None になるが、明示的に早期 skip して無駄な再分類を避ける)
    if (msg.category or "").lower() in {"geopolitical", "research"}:
        return None

    extracted = _extract_for_briefing(msg)
    actors = _resolve_actors(msg, registry)

    concrete_iocs = (
        len(extracted.cves)
        + len(extracted.ipv4)
        + len(extracted.ipv6)
        + len(extracted.domains)
        + len(extracted.urls)
        + len(extracted.md5)
        + len(extracted.sha1)
        + len(extracted.sha256)
    )
    techniques_count = len(extracted.mitre_techniques) + len(extracted.mitre_groups)

    if p.mode == "lenient":
        # 旧挙動: 何かしら 1 件あれば添付
        if concrete_iocs == 0 and techniques_count == 0 and not actors:
            return None
    else:
        # strict: 具体的 IOC が閾値以上 OR (actor かつ technique 両方)
        has_concrete = concrete_iocs >= p.min_concrete_iocs
        has_actor_and_technique = (
            p.require_actor_and_technique and bool(actors) and techniques_count >= 1
        )
        if not has_concrete and not has_actor_and_technique:
            return None

    # 2026-09-27: 記事 API と同じ組み立て (report 中心・主題にだけ関係・kuebiko 拡張、
    # src/cti/stix/)。description は report の説明が無いときの代わりに使う
    from src.cti.actor_normalizer import load_actor_aliases
    from src.cti.stix.article import build_article_bundle
    from src.cti.stix.facts import facts_from_briefing

    reg = registry or load_actor_aliases()
    facts = facts_from_briefing(
        msg,
        extracted,
        article_id=article_id or msg.title,
        registry=reg,
        # 言及は metadata の検出 + 本文走査の予備 (Grok 経路)。主題は保存時と同じ判定点で求める
        mentioned_actor_ids=tuple(a.id for a in _mentioned_actors(msg, reg)),
    )
    if not facts.summary:
        facts = replace(facts, summary=description or _default_description(msg))
    bundle = build_article_bundle(facts, reg)
    # ensure_ascii=False で日本語を可読に保持。コンパクト出力で添付サイズを抑える
    payload = json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # Phase 5P: Discord 上限 (8MB) を超える前にハード上限 6MB で打ち切る。
    # 超過時は添付スキップ (本文投稿は止めない graceful degradation)。
    if len(payload) > STIX_MAX_BYTES:
        _log.warning(
            "stix_bundle_too_large",
            size=len(payload),
            limit=STIX_MAX_BYTES,
            iocs_total=concrete_iocs,
            actors=len(actors),
            techniques=techniques_count,
        )
        return None
    return payload


def _collect_flat_iocs_and_techs(
    msg: BriefingMessage,
) -> tuple[list[str], list[str]]:
    """``BriefingMessage`` から (iocs, techniques) を集める。multi-embed の
    ``incidents[*].iocs`` / ``incidents[*].ttps`` も合算する。
    """
    iocs: list[str] = list(msg.iocs)
    techs: list[str] = list(msg.mitre_techniques)
    for inc in msg.incidents:
        iocs.extend(inc.iocs)
        techs.extend(inc.ttps)
    return _dedup_preserve_order(iocs), _dedup_preserve_order(techs)


def _dedup_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for s in items:
        key = s.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(key)
    return out


def _extract_for_briefing(msg: BriefingMessage) -> ExtractedIocs:
    """``BriefingMessage`` から型付き ``ExtractedIocs`` を作る (P4-10a-W1: M3/M4 対応)。

    1. ``msg.metadata['curated_iocs']`` に型付きキュレーション結果があれば文字列再抽出せず直結。
    2. 無い場合も ``extract_iocs(corpus)`` (33 TLD 限定) による再抽出を行わず、
       ``classify_ioc_value`` (全 ICANN + 特殊 TLD) と決定論フィルタ (出典・被害組織) を適用する。
       ``incidents[*].iocs`` も同一関門を通す (M4)。
    """
    from src.kb.stage1_consumers import resolver_for_domain_filter
    from src.pipeline.persistence import persisted_entities

    article_url = msg.sources[0].url if msg.sources else None
    _, _, norm_vorgs = persisted_entities(
        msg.metadata,
        str(msg.metadata.get("article_type") or ""),
        category=str(msg.category or ""),
    )
    kb = resolver_for_domain_filter() if norm_vorgs else None
    context_texts = (msg.title, msg.summary)

    curated = msg.metadata.get("curated_iocs")
    if isinstance(curated, dict):
        # Wave 2 以降: 単一関門の型付き結果をそのまま消費 (文字列再分類ゼロ)
        base = ExtractedIocs.model_validate(curated)
        if not msg.incidents:
            return base
        inc_iocs: list[str] = []
        inc_techs: list[str] = []
        for inc in msg.incidents:
            inc_iocs.extend(inc.iocs)
            inc_techs.extend(inc.ttps)
        extra = _classify_flat_list(
            _dedup_preserve_order(inc_iocs),
            _dedup_preserve_order(inc_techs),
            article_url=article_url,
            victim_orgs=norm_vorgs,
            context_texts=context_texts,
            kb=kb,
        )
        return ExtractedIocs(
            cves=tuple(dict.fromkeys((*base.cves, *extra.cves))),
            mitre_techniques=tuple(
                dict.fromkeys((*base.mitre_techniques, *extra.mitre_techniques))
            ),
            mitre_groups=tuple(dict.fromkeys((*base.mitre_groups, *extra.mitre_groups))),
            ipv4=tuple(dict.fromkeys((*base.ipv4, *extra.ipv4))),
            ipv6=tuple(dict.fromkeys((*base.ipv6, *extra.ipv6))),
            domains=tuple(dict.fromkeys((*base.domains, *extra.domains))),
            urls=tuple(dict.fromkeys((*base.urls, *extra.urls))),
            md5=tuple(dict.fromkeys((*base.md5, *extra.md5))),
            sha1=tuple(dict.fromkeys((*base.sha1, *extra.sha1))),
            sha256=tuple(dict.fromkeys((*base.sha256, *extra.sha256))),
            emails=tuple(dict.fromkeys((*base.emails, *extra.emails))),
        )

    iocs, techs = _collect_flat_iocs_and_techs(msg)
    return _classify_flat_list(
        iocs,
        techs,
        article_url=article_url,
        victim_orgs=norm_vorgs,
        context_texts=context_texts,
        kb=kb,
    )


def _classify_flat_list(
    iocs: list[str],
    techs: list[str],
    *,
    article_url: str | None = None,
    victim_orgs: list[str] | None = None,
    context_texts: tuple[str | None, ...] = (),
    kb: object | None = None,
) -> ExtractedIocs:
    """flat な文字列リストを ``classify_ioc_value`` で型分類し、出典・被害ドメインを除外する。"""
    cves: list[str] = []
    ipv4: list[str] = []
    ipv6: list[str] = []
    domains: list[str] = []
    urls: list[str] = []
    md5: list[str] = []
    sha1: list[str] = []
    sha256: list[str] = []
    vorgs = victim_orgs or []

    for raw in iocs:
        v = refang(raw).strip()
        if not v:
            continue
        cve_m = _CVE_RE.search(v)
        if cve_m:
            cves.append(cve_m.group(0).upper())
            continue
        if _IPV6_FULL_RE.match(v):
            ipv6.append(v)
            continue
        kind = classify_ioc_value(v)
        if kind is None:
            continue
        if kind in ("ioc_domain", "ioc_url"):
            if is_source_reference(v, article_url=article_url):
                continue
            if vorgs and is_victim_own_host(
                v,
                victim_orgs=vorgs,
                context_texts=context_texts,
                kb=kb,  # type: ignore[arg-type]
            ):
                continue
        if kind == "ioc_ip":
            ipv4.append(v)
        elif kind == "ioc_domain":
            domains.append(v)
        elif kind == "ioc_url":
            urls.append(v)
        elif kind == "ioc_md5":
            md5.append(v)
        elif kind == "ioc_sha1":
            sha1.append(v)
        elif kind == "ioc_sha256":
            sha256.append(v)

    tech_extracted = extract_iocs("\n".join(techs)) if techs else ExtractedIocs()
    return ExtractedIocs(
        cves=tuple(dict.fromkeys((*cves, *tech_extracted.cves))),
        mitre_techniques=tech_extracted.mitre_techniques,
        mitre_groups=tech_extracted.mitre_groups,
        ipv4=tuple(dict.fromkeys(ipv4)),
        ipv6=tuple(dict.fromkeys(ipv6)),
        domains=tuple(dict.fromkeys(domains)),
        urls=tuple(dict.fromkeys(urls)),
        md5=tuple(dict.fromkeys(md5)),
        sha1=tuple(dict.fromkeys(sha1)),
        sha256=tuple(dict.fromkeys(sha256)),
    )


def _reclassify(iocs: list[str], techs: list[str]) -> ExtractedIocs:
    """後方互換エイリアス: ``_classify_flat_list`` へ委譲する (P4-10a-W1)。"""
    return _classify_flat_list(iocs, techs)


def _resolve_actors(
    msg: BriefingMessage,
    registry: ActorAliasRegistry | None,
) -> list[ActorAlias]:
    """``metadata["detected_actor_ids"]`` を ``ActorAlias`` のリストに解決。

    保存された ID が無い場合は ``msg`` のテキスト要素 (title + bluf + summary
    + incidents[*].body) を走査してフォールバック検出する (Grok 経路など、
    ``_process_article`` を通っていない briefing でも actor を拾うため)。
    レジストリ未指定の場合は空リスト。
    """
    if registry is None:
        return []
    # subject-gate (2026-07-29): STIX は外部連携 (TIP 等) に流れるため誤帰属流出が高コスト。
    # post 時点では subject_actor_ids が未計算のため、judgment の主題 actor
    # (routing_flags["primary_actor_id"]、mention 集合内に gate 済み) を主題 proxy に使い、
    # 特定できれば threat-actor をそれのみに絞る。primary 不明 (legacy/未評価/主題なし) の
    # ときだけ従来の mention/本文走査 fallback に委ねる。
    rf = msg.metadata.get("routing_flags")
    if isinstance(rf, dict):
        primary = str(rf.get("primary_actor_id") or "").strip()
        if primary:
            actor = registry.by_id(primary)
            return [actor] if actor is not None else []
    raw = msg.metadata.get("detected_actor_ids")
    if isinstance(raw, list) and raw:
        out: list[ActorAlias] = []
        for actor_id in raw:
            if not isinstance(actor_id, str):
                continue
            actor = registry.by_id(actor_id)
            if actor is not None:
                out.append(actor)
        if out:
            return out

    # フォールバック: BriefingMessage 内のテキストを scan
    parts: list[str] = [msg.title, msg.bluf, msg.summary]
    for inc in msg.incidents:
        parts.append(inc.heading)
        parts.append(inc.body)
        if inc.related_actor:
            parts.append(inc.related_actor)
    return registry.find_all("\n".join(p for p in parts if p))


def _mentioned_actors(msg: BriefingMessage, registry: ActorAliasRegistry) -> list[ActorAlias]:
    """言及されたアクター (metadata の検出。無ければ本文走査 — Grok 経路)。

    主題の絞り込みはしない — STIX では言及も report に載せ、関係は主題にだけ張る
    (src/cti/stix/article.py)。
    """
    raw = msg.metadata.get("detected_actor_ids")
    if isinstance(raw, list) and raw:
        found = [a for x in raw if isinstance(x, str) and (a := registry.by_id(x)) is not None]
        if found:
            return found
    parts: list[str] = [msg.title, msg.bluf, msg.summary]
    for inc in msg.incidents:
        parts.extend([inc.heading, inc.body, inc.related_actor or ""])
    return registry.find_all("\n".join(p for p in parts if p))


def _default_description(msg: BriefingMessage) -> str:
    """Bundle の note に入れる説明文 (元記事 URL を含む)。"""
    src_url = ""
    if msg.sources:
        src_url = msg.sources[0].url
    title = msg.title or "(no title)"
    if src_url:
        return f"{title} ({src_url})"
    return title


def make_attachment_filename(
    *,
    importance: str,
    article_id: str,
) -> str:
    """添付ファイル名を組む。

    例: ``stix-high-a3b1c2d4.json``
    article_id は短いハッシュにして filesystem-friendly にする。
    """
    import hashlib

    digest = hashlib.sha256(article_id.encode("utf-8")).hexdigest()[:8]
    return f"stix-{importance}-{digest}.json"
