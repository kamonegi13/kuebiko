"""IOC 単一キュレーション関門 (P4-10a-W2 / 契約 #1: 1 事実 1 所有者)。

従来は ``briefing.py`` で ``verify_iocs_with_llm(extracted)`` の直後に無検証の
``summary.iocs`` を合流していたため、verifier が DROP した被害組織ドメイン・共有基盤が
復活していた。本モジュールで以下を単一の型付き関門に一本化する:

1. ``extract_iocs(body)`` (URL 許可集合は body のみ: 2026-06-16 R-B 厳守)
2. ``link_text`` からは非 URL 候補 (domain/ip/hash/email) のみ追加
3. ``summary.iocs`` は defang 後の値が ``title + body + link_text`` に実在することを
   決定論で必須化 (M6: 幻覚遮断) し、非 URL・非 CVE 候補を構文検証して統合
4. ``is_source_reference`` / ``filter_benign`` / self-URL 除外を LLM 審査 **前** に適用 (M7)
5. ``verify_iocs_with_llm_detailed`` を 1 回だけ実行 (CVE は現行契約どおり分離、M8)
   - 無効/例外時は本文実在の決定論抽出分のみ残し ``summary.iocs`` 単独分を落とす (契約 #8 縮退)
6. 正規化済 ``victim_orgs`` に対し ``is_victim_own_host`` (近傍 ``_HOSTING_CUE`` 付) を適用し、
   URL と host の不整合も除去
7. 入口 DROP を構造化監査ログ (``ioc_curated_drop``) で記録
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.cti.ioc_extractor import (
    ExtractedIocs,
    classify_ioc_value,
    extract_iocs,
    filter_benign,
    filter_llm_iocs,
    refang,
)
from src.cti.ioc_source_filter import is_source_reference, normalize_host
from src.cti.ioc_victim_filter import is_victim_own_host
from src.logging_config import get_logger

if TYPE_CHECKING:
    from src.kb.resolver import KnowledgeResolver
    from src.tools.llm_client import LLMClient

_log = get_logger(__name__)
_CVE_RE = re.compile(r"CVE-(?:19|20)\d{2}-\d{4,7}", re.IGNORECASE)
_IPV6_RE = re.compile(
    r"^(?:[A-Fa-f0-9]{1,4}:){7}[A-Fa-f0-9]{1,4}$"
    r"|^(?:[A-Fa-f0-9]{1,4}:){1,7}:(?:[A-Fa-f0-9]{1,4}:){0,6}[A-Fa-f0-9]{1,4}$"
)
CURATION_VERSION = 1


@dataclass(frozen=True)
class CurationResult:
    """単一キュレーション関門の出力 (Discord / STIX / persistence 共通正本)。"""

    extracted: ExtractedIocs
    flat_iocs: list[str]
    curation_ver: int
    degraded: bool = False
    dropped_count: int = 0


def _log_drop(
    *,
    article_id: str,
    ioc_type: str,
    value: str,
    stage: str,
    reason: str,
    rubric_ver: int,
) -> None:
    _log.info(
        "ioc_curated_drop",
        article_id=article_id,
        ioc_type=ioc_type,
        value=value,
        stage=stage,
        reason=reason[:120],
        rubric_ver=rubric_ver,
    )


def _norm_url(u: str) -> str:
    return u.strip().rstrip("/").lower()


def _dedup_ci(values: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        key = v.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(v.strip())
    return tuple(out)


def _collect_grounded_llm_candidates(
    summary_iocs: Sequence[str],
    *,
    grounding_corpus_cf: str,
    article_id: str,
    rubric_ver: int,
) -> tuple[dict[str, list[str]], list[str], int]:
    """``summary.iocs`` から本文実在・構文検証済の非 URL 候補と CVE を分離抽出する (M6/M8)。"""
    buckets: dict[str, list[str]] = {
        "ipv4": [],
        "ipv6": [],
        "domains": [],
        "md5": [],
        "sha1": [],
        "sha256": [],
    }
    llm_cves: list[str] = []
    dropped = 0
    for raw in filter_llm_iocs(summary_iocs):
        val = refang(raw).strip()
        if not val:
            continue
        if val.lower().startswith(("http://", "https://")):
            _log_drop(
                article_id=article_id,
                ioc_type="url",
                value=val,
                stage="llm_url_policy",
                reason="urls_restricted_to_body_regex",
                rubric_ver=rubric_ver,
            )
            dropped += 1
            continue
        cve_m = _CVE_RE.search(val)
        if cve_m:
            cve_id = cve_m.group(0).upper()
            if cve_id.casefold() in grounding_corpus_cf:
                llm_cves.append(cve_id)
            else:
                _log_drop(
                    article_id=article_id,
                    ioc_type="cve",
                    value=cve_id,
                    stage="grounding",
                    reason="not_in_source_text",
                    rubric_ver=rubric_ver,
                )
                dropped += 1
            continue
        if val.casefold() not in grounding_corpus_cf:
            _log_drop(
                article_id=article_id,
                ioc_type="llm_candidate",
                value=val,
                stage="grounding",
                reason="not_in_source_text",
                rubric_ver=rubric_ver,
            )
            dropped += 1
            continue
        if _IPV6_RE.match(val):
            buckets["ipv6"].append(val)
            continue
        kind = classify_ioc_value(val)
        if kind == "ioc_ip":
            buckets["ipv4"].append(val)
        elif kind == "ioc_domain":
            buckets["domains"].append(val)
        elif kind == "ioc_md5":
            buckets["md5"].append(val)
        elif kind == "ioc_sha1":
            buckets["sha1"].append(val)
        elif kind == "ioc_sha256":
            buckets["sha256"].append(val)
    return buckets, llm_cves, dropped


def _pre_filter_hosts(
    domains: Sequence[str],
    urls: Sequence[str],
    *,
    article_url: str,
    article_id: str,
    rubric_ver: int,
) -> tuple[tuple[str, ...], tuple[str, ...], int]:
    """LLM 審査前に benign / self-URL / source_reference / noise を決定論で落とす (M7)。"""
    self_norm = _norm_url(article_url) if article_url else ""
    benign_ok_doms = set(filter_benign(domains))
    benign_ok_urls = set(filter_benign(urls))
    kept_doms: list[str] = []
    kept_urls: list[str] = []
    dropped = 0
    for d in _dedup_ci(domains):
        if d not in benign_ok_doms or is_source_reference(d, article_url=article_url or None):
            _log_drop(
                article_id=article_id,
                ioc_type="domain",
                value=d,
                stage="source_or_noise",
                reason="benign_or_source_reference",
                rubric_ver=rubric_ver,
            )
            dropped += 1
            continue
        kept_doms.append(d)
    for u in _dedup_ci(urls):
        if (
            (self_norm and _norm_url(u) == self_norm)
            or u not in benign_ok_urls
            or is_source_reference(u, article_url=article_url or None)
        ):
            _log_drop(
                article_id=article_id,
                ioc_type="url",
                value=u,
                stage="source_or_noise",
                reason="self_or_source_reference",
                rubric_ver=rubric_ver,
            )
            dropped += 1
            continue
        kept_urls.append(u)
    return tuple(kept_doms), tuple(kept_urls), dropped


def _filter_victim_hosts(
    extracted: ExtractedIocs,
    *,
    victim_orgs: Sequence[str],
    context_texts: tuple[str | None, ...],
    article_id: str,
    rubric_ver: int,
    kb: KnowledgeResolver | None,
) -> tuple[ExtractedIocs, int]:
    """正規化済 ``victim_orgs`` に一致する正規サイトを除外し URL/host 整合を保つ。"""
    vorgs = [o.strip() for o in victim_orgs if o and o.strip()]
    if not vorgs:
        return extracted, 0
    dropped_hosts: set[str] = set()
    kept_doms: list[str] = []
    dropped = 0
    for d in extracted.domains:
        matched_org = is_victim_own_host(d, victim_orgs=vorgs, context_texts=context_texts, kb=kb)
        if matched_org:
            dropped_hosts.add(normalize_host(d))
            _log_drop(
                article_id=article_id,
                ioc_type="domain",
                value=d,
                stage="victim_host",
                reason=f"victim_org:{matched_org}",
                rubric_ver=rubric_ver,
            )
            dropped += 1
            continue
        kept_doms.append(d)

    kept_urls: list[str] = []
    for u in extracted.urls:
        host = normalize_host(u)
        matched_org = (
            "host_dropped"
            if host and host in dropped_hosts
            else is_victim_own_host(u, victim_orgs=vorgs, context_texts=context_texts, kb=kb)
        )
        if matched_org:
            _log_drop(
                article_id=article_id,
                ioc_type="url",
                value=u,
                stage="victim_host",
                reason=f"victim_org:{matched_org}",
                rubric_ver=rubric_ver,
            )
            dropped += 1
            continue
        kept_urls.append(u)

    return extracted.model_copy(
        update={"domains": tuple(kept_doms), "urls": tuple(kept_urls)}
    ), dropped


async def curate_article_iocs(
    *,
    body: str,
    summary_iocs: Sequence[str],
    article_url: str = "",
    article_id: str = "",
    title: str = "",
    summary_text: str = "",
    link_text: str = "",
    victim_orgs: Sequence[str] = (),
    verify_llm: LLMClient | None = None,
    kb: KnowledgeResolver | None = None,
) -> CurationResult:
    """記事 1 件の IOC を単一関門で抽出・接地・検証・被害組織除外する (P4-10a-W2)。"""
    from src.cti.ioc_llm_verifier import (
        current_verifier_rubric_version,
        verify_iocs_with_llm_detailed,
    )

    rubric_ver = current_verifier_rubric_version()
    # 1. 本文 regex 抽出 (URL 許可集合は body のみ: R-B) + link_text は非 URL のみ (M7)
    body_ext = extract_iocs(body, source_url=article_url)
    link_ext = extract_iocs(link_text, source_url=article_url) if link_text else ExtractedIocs()

    context_corpus = "\n".join(p for p in (title, body, link_text) if p)
    grounding_cf = refang(context_corpus).casefold()

    # 2. summary.iocs の本文実在チェック & 構文検証 (M6) + CVE 分離 (M8)
    llm_buckets, llm_cves, drop_n = _collect_grounded_llm_candidates(
        summary_iocs,
        grounding_corpus_cf=grounding_cf,
        article_id=article_id,
        rubric_ver=rubric_ver,
    )

    # 決定論抽出分 (縮退時のフォールバック正本: body + link_text 非 URL)
    det_doms, det_urls, pre_drop_det = _pre_filter_hosts(
        (*body_ext.domains, *link_ext.domains),
        body_ext.urls,
        article_url=article_url,
        article_id=article_id,
        rubric_ver=rubric_ver,
    )
    det_base = ExtractedIocs(
        cves=body_ext.cves,
        mitre_techniques=body_ext.mitre_techniques,
        mitre_groups=body_ext.mitre_groups,
        ipv4=_dedup_ci((*body_ext.ipv4, *link_ext.ipv4)),
        ipv6=_dedup_ci((*body_ext.ipv6, *link_ext.ipv6)),
        domains=det_doms,
        urls=det_urls,
        md5=_dedup_ci((*body_ext.md5, *link_ext.md5)),
        sha1=_dedup_ci((*body_ext.sha1, *link_ext.sha1)),
        sha256=_dedup_ci((*body_ext.sha256, *link_ext.sha256)),
        emails=_dedup_ci((*body_ext.emails, *link_ext.emails)),
    )

    # LLM 候補 (det_base 未収録の差分のみ) を統合・事前フィルタ
    det_dom_set = {d.lower() for d in det_base.domains}
    extra_llm_doms = [d for d in llm_buckets["domains"] if d.lower() not in det_dom_set]
    kept_llm_doms, _, pre_drop_llm = _pre_filter_hosts(
        extra_llm_doms,
        (),
        article_url=article_url,
        article_id=article_id,
        rubric_ver=rubric_ver,
    )
    merged_doms = _dedup_ci((*det_base.domains, *kept_llm_doms))
    merged_urls = det_base.urls
    drop_n += pre_drop_det + pre_drop_llm
    candidates = det_base.model_copy(
        update={
            "ipv4": _dedup_ci((*det_base.ipv4, *llm_buckets["ipv4"])),
            "ipv6": _dedup_ci((*det_base.ipv6, *llm_buckets["ipv6"])),
            "domains": merged_doms,
            "urls": merged_urls,
            "md5": _dedup_ci((*det_base.md5, *llm_buckets["md5"])),
            "sha1": _dedup_ci((*det_base.sha1, *llm_buckets["sha1"])),
            "sha256": _dedup_ci((*det_base.sha256, *llm_buckets["sha256"])),
        }
    )

    # 3. 単一 LLM 審査 & 契約 #8 縮退 (M8)
    degraded = False
    if verify_llm is None:
        degraded = True
        verified = det_base
        _log.info("ioc_curation_degraded", article_id=article_id, reason="verifier_disabled")
    else:
        vres = await verify_iocs_with_llm_detailed(
            candidates, context_corpus, llm=verify_llm, article_id=article_id
        )
        for itype, val, reason in vres.dropped:
            _log_drop(
                article_id=article_id,
                ioc_type=itype,
                value=val,
                stage="llm_verify",
                reason=reason,
                rubric_ver=rubric_ver,
            )
        drop_n += len(vres.dropped)
        if vres.failed:
            degraded = True
            verified = det_base
            _log.warning("ioc_curation_degraded", article_id=article_id, reason="verifier_failed")
        else:
            verified = vres.extracted

    # 4. CVE は現行契約どおり合流 (summary.iocs の本文実在 CVE + 審査通過本文 CVE、M8)
    merged_cves = _dedup_ci((*llm_cves, *verified.cves))
    verified = verified.model_copy(update={"cves": merged_cves})

    # 5. 正規化済 victim_orgs で被害組織正規サイトを除外 (URL/host 整合込み)
    final_ext, vdrop = _filter_victim_hosts(
        verified,
        victim_orgs=victim_orgs,
        context_texts=(title, summary_text, body),
        article_id=article_id,
        rubric_ver=rubric_ver,
        kb=kb,
    )
    drop_n += vdrop

    return CurationResult(
        extracted=final_ext,
        flat_iocs=list(final_ext.all_iocs),
        curation_ver=0 if degraded else CURATION_VERSION,
        degraded=degraded,
        dropped_count=drop_n,
    )


__all__ = ["CURATION_VERSION", "CurationResult", "curate_article_iocs"]
