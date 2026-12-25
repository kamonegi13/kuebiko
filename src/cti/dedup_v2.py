"""投稿直前の重複判定の取りこぼしを埋める部品 (2026-11-28、出力監査 P13)。

11-26〜28 の配信で同じ事案が別媒体から同じチャンネルへ 2〜3 本届いた原因のうち、
victim_org 側の 3 点 (法人格揺れ / 同一 run 内メモリ / まとめ記事を根にしない) を扱う。
(``DEDUP_CVE_SET`` は 2026-12-25 に撤去 — 35 組の Opus 裁定で same 25/35 = 71.4% と
基準 90% に未達。月例更新総括 vs 個別ゼロデイ解説や無関係記事まで誤抑止したため。)
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Sequence
from typing import Literal

from src.storage.run_history import ArticleRecord, RunHistoryRepository

Mode = Literal["0", "shadow", "1"]

VICTIM_ORG_V2_ENV = "DEDUP_VICTIM_ORG_V2"

#: 同じ run の中の記憶に載せる被害組織数の上限 (リーク一覧・まとめ記事は載せない)
IN_RUN_MAX_ORGS = 3

_CORPORATE_FORMS = (
    "株式会社",
    "(株)",
    "㈱",
    "有限会社",
    "合同会社",
    "一般社団法人",
    "一般財団法人",
)
_SPACE_RE = re.compile(r"[\s　・･\-‐_.,]+")


def _mode(env: str) -> Mode:
    raw = os.environ.get(env, "0").strip().lower()
    if raw == "shadow":
        return "shadow"
    if raw in ("1", "on", "true"):
        return "1"
    return "0"


def victim_org_v2_mode() -> Mode:
    """``DEDUP_VICTIM_ORG_V2`` (不明な値は 0 = 従来どおり)。"""
    return _mode(VICTIM_ORG_V2_ENV)


def normalize_org(name: str) -> str:
    """被害組織名の照合鍵 (NFKC・小文字・日本の法人格と空白・中黒を除く)。

    英語の法人格 (Inc / Corp 等) は扱わない: 別組織を同一視する害が大きい。
    除いた結果が空なら元の名前の小文字を返す。
    """
    text = unicodedata.normalize("NFKC", name or "").strip().lower()
    stripped = text
    for form in _CORPORATE_FORMS:
        stripped = stripped.replace(unicodedata.normalize("NFKC", form).lower(), "")
    stripped = _SPACE_RE.sub("", stripped)
    return stripped or text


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
    "VICTIM_ORG_V2_ENV",
    "find_recent_org_match",
    "normalize_org",
    "org_keys",
    "victim_org_v2_mode",
]
