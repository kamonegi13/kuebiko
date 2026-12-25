"""投稿直前の victim_org 重複照合 (2026-12-25 一本化・常時 ON)。

正規化は ``src.cti.org_normalizer.org_match_key`` を SSoT に統一し、
同一 run 内メモリ (一覧・まとめを除く) と DB の非まとめ・配信済み根の照合を行う。
(``DEDUP_VICTIM_ORG_V2`` / ``DEDUP_VICTIM_PRIMARY`` / ``DEDUP_ROOT_DELIVERED`` は 2026-12-25
に 1 つの常時 ON 規則へ統合、``DEDUP_CVE_SET`` は同日撤去。)
"""

from __future__ import annotations

from collections.abc import Sequence

from src.cti.org_normalizer import org_match_key
from src.storage.run_history import ArticleRecord, RunHistoryRepository

#: 同じ run の中の記憶に載せる被害組織数の上限 (リーク一覧・まとめ記事は載せない)
IN_RUN_MAX_ORGS = 3


def normalize_org(name: str) -> str:
    """被害組織名の照合鍵 (``org_normalizer.org_match_key`` SSoT へ委譲)。"""
    return org_match_key(name)


def org_keys(orgs: Sequence[str]) -> list[str]:
    """被害組織名の照合鍵 (空・重複を除く、順序保持)。"""
    keys: list[str] = []
    for org in orgs:
        key = normalize_org(org)
        if key and key not in keys:
            keys.append(key)
    return keys


def find_recent_org_match(
    repo: RunHistoryRepository,
    victim_orgs: Sequence[str],
    *,
    within_hours: int,
    exclude_article_id: str | None,
    delivered_only: bool = False,
    primary_only: bool = False,
) -> tuple[str, ArticleRecord] | None:
    """法人格を正規化した被害組織名で、直近に配信済みの非まとめ記事を探す (新しい順)。

    まとめ記事 (``article_kinds`` が roundup) は根にしない — 同じ組織名を載せたまとめ記事が
    根になると、まとめ記事の免除で本来の根の個別記事まで見逃していた (原因 3)。

    ``delivered_only`` (``DEDUP_ROOT_DELIVERED``) は実際に配信した行だけを根にする。
    ``primary_only`` (``DEDUP_VICTIM_PRIMARY``) は正規化した鍵で見つかった候補のうち、
    主たる被害組織 (列の先頭) どうしが一致し、どちらも一覧の規模でなく、根の種別が
    ``ROOT_EXEMPT_KINDS`` (roundup・stats) でないものだけを根にする
    (``src/cti/dedup_strict.py`` と同じ線を、正規化した鍵の上で当てる)。
    """
    from src.cti.dedup_strict import ROOT_EXEMPT_KINDS, VICTIM_LISTING_MIN
    from src.eventnews.models import ROUNDUP_KIND

    new_keys = org_keys(victim_orgs)
    keys = set(new_keys)
    if not keys:
        return None
    if primary_only and len(new_keys) >= VICTIM_LISTING_MIN:
        return None
    rows = repo.list_recent_posted_entity_values(
        "victim_org",
        within_hours=within_hours,
        exclude_article_id=exclude_article_id,
        delivered_only=delivered_only,
    )
    hits = [(r, v) for r, v in rows if keys & set(org_keys(v))]
    if not hits:
        return None
    kinds = repo.get_article_kinds([r.article_id for r, _ in hits])
    exempt = ROOT_EXEMPT_KINDS if primary_only else frozenset({ROUNDUP_KIND})
    for record, values in hits:
        if kinds.get(record.article_id) in exempt:
            continue
        if primary_only:
            root_keys = org_keys(values)
            if len(root_keys) >= VICTIM_LISTING_MIN or root_keys[0] != new_keys[0]:
                continue
            return new_keys[0], record
        matched = sorted(keys & set(org_keys(values)))[0]
        return matched, record
    return None


__all__ = [
    "IN_RUN_MAX_ORGS",
    "find_recent_org_match",
    "normalize_org",
    "org_keys",
]
