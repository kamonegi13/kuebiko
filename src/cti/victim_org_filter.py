"""victim_org のベンダ混入を決定論で遮断する SSoT (2026-08-19)。

判定基準は「**含めないもの**: ベンダ / ソフトメーカー (脆弱性・製品の提供元)」と
明記しているが、30 日実測で Google 19 / Microsoft 17 / Cisco 6 等 **49 件**が混入し、
地図の組織本社プロットと被害国 KPI に偽の点を出していた。中身はバグバウンティの
報奨金記事・製品対応記事で、いずれも被害組織ではない。

⭐ **指示では止まらない** — 同日 summarizer (判定基準の強化で逆に悪化) / judgment
(禁止事項を明記しても政党・個人・防御側を収穫) と同じ性質。決定論の関門で止める。

⚠ **保守則: そのベンダ自身が侵害された記事は残す**。「OpenAI 社内 Slack 侵害」の
ような実被害を巻き込まないため、category が breach / incident の行は遮断しない
(2026-08-01 の掃除 script が確立した規約をそのまま引き継ぐ)。

取込 filter (persistence) / 掃除 script (purge_vendor_victim_org) が共有する。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from src.cti.org_normalizer import org_match_key
from src.cti.vendors_vocab import load_vendors_vocab

if TYPE_CHECKING:
    from src.kb.resolver import KnowledgeResolver

# 実測で victim_org に混入した提供元。SSoT は config/cti/vendors.yaml (G-08)。
# ⚠ 列挙は攻めてよい — 実侵害は下の category 条件が保護するため、過剰に弾いても実害記事は残る。
VENDOR_DENYLIST: frozenset[str] = load_vendors_vocab().vendors

# 実被害の可能性があるため遮断しない category (そのベンダ自身が侵害された記事)。
PROTECTED_CATEGORIES: frozenset[str] = frozenset({"breach", "incident"})

_VENDOR_DENYLIST_KEYS: frozenset[str] = frozenset(
    k for v in VENDOR_DENYLIST if (k := org_match_key(v))
)


def is_vendor_noise(
    org: str,
    category: str | None,
    *,
    article_vendors: Sequence[str] = (),
    article_products: Sequence[str] = (),
    kb: KnowledgeResolver | None = None,
) -> bool:
    """``org`` を victim_org として保存すべきでないか (純粋関数)。

    ⚠ category が breach / incident なら常に False — ベンダ自身の侵害記事を守る。
    消費者 #6 (`KB_VENDOR_NOISE_FILTER`, H7):
      その記事自身が抽出した `article_vendors` / `article_products` の提供元と
      `same_entity` 一致する場合のみ除去する (NVD に載るだけで一律除去しない)。
    """
    if category is not None and category.strip().lower() in PROTECTED_CATEGORIES:
        return False
    low = org.strip().lower()
    if low in VENDOR_DENYLIST:
        return True
    key = org_match_key(org)
    if bool(key) and key in _VENDOR_DENYLIST_KEYS:
        return True
    if kb is not None and (article_vendors or article_products):
        from src.kb.flags import emit_kb_shadow, kb_vendor_noise_filter_mode
        from src.kb.models import ResolutionContext

        mode = kb_vendor_noise_filter_mode()
        if mode != "0":
            pub_ctx = ResolutionContext(allow_local_override=False)
            org_res = kb.resolve_org(org, ctx=pub_ctx)
            if org_res.kind == "entity" and org_res.confidence == "high" and org_res.entity:
                org_cid = org_res.entity.cluster_id
                matched = any(kb.same_entity(org, v)[0] for v in article_vendors if v and v.strip())
                if not matched:
                    matched = any(
                        kb.vendor_cluster_for_product(p) == org_cid
                        for p in article_products
                        if p and p.strip()
                    )
                if matched:
                    if mode == "shadow":
                        emit_kb_shadow("vendor_noise_filter", cluster_id=org_cid)
                        return False
                    return True
    return False
