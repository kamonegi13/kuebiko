"""Stage 2: 最小事実カード (`KBContextCard`) の決定的レンダラ (KB-4-01 / H13・M4・M-a)。

設計契約:
- 最大 5 エンティティ、合計 300 字以内 (超過する行は丸ごと落とし、行途中で切らない)。
- 優先順位は単一の固定キー ``(-int(is_critical_infra), -int(country_iso == 'JP'), kind_rank, key)``
  (Python ASCII コードポイント昇順、入力順に依存しない完全決定的出力)。
- 高信頼の公開事実 (``confidence == "high"``) のみ記載。
  **``local_override`` (``local:``) は本番推論・評価・SFT 教師のすべてで出力禁止 (M-a)**。
- 0 件のときは空文字 ``""`` を返す (ヘッダ自体を出力しない)。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import yaml

from src.cti.diamond_model import nation_label_ja
from src.cti.nisc_sectors import NISC_SECTORS
from src.kb.models import KBResolution, MergedEntity, ResolutionContext
from src.tools import env

if TYPE_CHECKING:
    from src.kb.resolver import KnowledgeResolver

FACT_CARD_HEADER = "[参考: 確認済み基本情報（一般属性。本文の記述と矛盾する場合は本文を優先）]"
MAX_FACT_CARD_ENTITIES = 5
MAX_FACT_CARD_CHARS = 300

_VICTIM_SECTORS_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "cti" / "victim_sectors.yaml"
)

_KIND_RANK: dict[str, int] = {
    "organization": 0,
    "government": 0,
    "vendor": 1,
    "product": 2,
}


@lru_cache(maxsize=1)
def _sector_labels_ja() -> dict[str, str]:
    try:
        raw = yaml.safe_load(_VICTIM_SECTORS_PATH.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    canonical = raw.get("canonical") if isinstance(raw, dict) else None
    if not isinstance(canonical, dict):
        return {}
    out: dict[str, str] = {}
    for key, spec in canonical.items():
        if isinstance(spec, dict) and spec.get("display"):
            out[str(key)] = str(spec["display"])
    return out


def enabled_fact_card_steps() -> frozenset[str]:
    """``KB_PROMPT_FACT_CARD_STEPS`` (csv) に登録された step 名集合を返す。"""
    raw = env.flag("KB_PROMPT_FACT_CARD_STEPS", "").strip()
    if not raw:
        return frozenset()
    return frozenset(tok.strip() for tok in raw.split(",") if tok.strip())


def is_fact_card_enabled_for_step(step_name: str) -> bool:
    """指定 step で Stage 2 最小事実カードの注入が有効か返す。"""
    return step_name.strip() in enabled_fact_card_steps()


def _is_local_entity(ent: MergedEntity) -> bool:
    return (
        ent.cluster_id.startswith("local:")
        or ent.has_local_override
        or any(eid.startswith("local:") for eid in ent.entity_ids)
    )


def _format_entity_name(ent: MergedEntity) -> str:
    base = ent.canonical_name_ja or ent.canonical_name
    alt = ent.canonical_name_en if ent.canonical_name_ja else None
    if alt and alt.casefold() != base.casefold() and len(alt) <= 32:
        return f"{base} ({alt})"
    return base


def _format_entity_line(
    ent: MergedEntity,
    *,
    parent_info: tuple[str, str | None] | None = None,
    vendor_info: tuple[str, str | None] | None = None,
) -> str:
    name = _format_entity_name(ent)
    if ent.entity_kind == "product":
        if vendor_info is not None:
            v_name, v_iso = vendor_info
            v_tail = f"{v_name} / {v_iso}" if v_iso else v_name
            return f"- {name}: 製品 (提供元: {v_tail})"
        return f"- {name}: 製品"

    parts: list[str] = []
    if ent.country_iso:
        parts.append(nation_label_ja(ent.country_iso))
    sector_map = _sector_labels_ja()
    if ent.is_critical_infra:
        nisc_ja = NISC_SECTORS.get(ent.nisc_sector or "", "")
        if nisc_ja and ent.sector_canonical:
            parts.append(f"重要インフラ({nisc_ja}・{ent.sector_canonical})")
        elif nisc_ja:
            parts.append(f"重要インフラ({nisc_ja})")
        else:
            parts.append("重要インフラ")
    elif ent.sector_canonical:
        parts.append(sector_map.get(ent.sector_canonical, ent.sector_canonical))

    body = " / ".join(parts) if parts else "確認済組織"
    if parent_info is not None:
        p_name, p_iso = parent_info
        p_tail = f"{p_name} / {p_iso}" if p_iso else p_name
        body = f"{body} (親会社: {p_tail})"
    return f"- {name}: {body}"


def _format_country_only_line(res: KBResolution) -> str | None:
    iso = res.effective_country_iso
    if not iso:
        return None
    label = res.query.strip()
    if not label:
        return None
    if iso == "JP":
        return f"- {label}: 日本の登録法人 (確認済)"
    return f"- {label}: {nation_label_ja(iso)}の組織 (確認済)"


def render_fact_card(
    resolutions: Sequence[KBResolution],
    *,
    parents: Mapping[str, tuple[str, str | None]] | None = None,
    product_vendors: Mapping[str, tuple[str, str | None]] | None = None,
    max_entities: int = MAX_FACT_CARD_ENTITIES,
    max_chars: int = MAX_FACT_CARD_CHARS,
) -> str:
    """高信頼公開解決結果の列から決定的・300 字以内の最小事実カードを生成する。"""
    if max_entities <= 0 or max_chars <= len(FACT_CARD_HEADER):
        return ""

    parent_map = parents or {}
    vendor_map = product_vendors or {}

    # (sort_key, dedup_id, formatted_line)
    candidates: dict[str, tuple[tuple[int, int, int, str], str]] = {}
    for res in resolutions:
        if res.confidence != "high":
            continue
        if res.kind == "entity" and res.entity is not None:
            ent = res.entity
            if _is_local_entity(ent):
                continue
            dedup_key = f"e:{ent.cluster_id}"
            if dedup_key in candidates:
                continue
            line = _format_entity_line(
                ent,
                parent_info=parent_map.get(ent.cluster_id),
                vendor_info=vendor_map.get(ent.cluster_id),
            )
            sort_key = (
                -int(ent.is_critical_infra),
                -int(ent.country_iso == "JP"),
                _KIND_RANK.get(ent.entity_kind, 1),
                ent.cluster_id,
            )
            candidates[dedup_key] = (sort_key, line)
        elif res.kind == "country_only":
            line_opt = _format_country_only_line(res)
            if line_opt is None:
                continue
            dedup_key = f"c:{res.norm_key or res.query.strip().lower()}"
            if dedup_key in candidates:
                continue
            sort_key = (
                0,
                -int(res.effective_country_iso == "JP"),
                3,
                dedup_key,
            )
            candidates[dedup_key] = (sort_key, line_opt)

    if not candidates:
        return ""

    ordered = sorted(candidates.values(), key=lambda item: item[0])
    chosen_lines: list[str] = []
    current_len = len(FACT_CARD_HEADER)
    for _, line in ordered:
        if len(chosen_lines) >= max_entities:
            break
        added = 1 + len(line)  # "\n" + line
        if current_len + added > max_chars:
            continue
        chosen_lines.append(line)
        current_len += added

    if not chosen_lines:
        return ""
    return FACT_CARD_HEADER + "\n" + "\n".join(chosen_lines)


def render_fact_card_for_mentions(
    resolver: KnowledgeResolver,
    *,
    orgs: Sequence[str] = (),
    products: Sequence[str] = (),
    context: ResolutionContext | None = None,
    max_entities: int = MAX_FACT_CARD_ENTITIES,
    max_chars: int = MAX_FACT_CARD_CHARS,
) -> str:
    """構造化抽出済みの組織名・製品名群を解決し、最小事実カードを返す (local: 強制遮断)。"""
    ctx = context or ResolutionContext(allow_local_override=False)
    safe_ctx = ResolutionContext(
        domains_in_article=ctx.domains_in_article,
        cities_in_article=ctx.cities_in_article,
        jp_pref_codes=ctx.jp_pref_codes,
        article_countries=ctx.article_countries,
        allow_local_override=False,
    )
    resolutions: list[KBResolution] = []
    for org in orgs:
        if org and org.strip():
            resolutions.append(resolver.resolve_org(org, ctx=safe_ctx))
    for prod in products:
        if prod and prod.strip():
            resolutions.append(resolver.resolve_product(prod))
    return render_fact_card(
        resolutions,
        max_entities=max_entities,
        max_chars=max_chars,
    )


def attach_fact_card(
    prompt: str,
    card: str,
    *,
    placement: Literal["suffix", "inline"] = "suffix",
    inline_anchor: str | None = None,
) -> str:
    """本番・教師共用の KB 事実カード配置ヘルパ (WF-1-04 / H-7: prefix 配置を禁止)。

    - ``placement="suffix"``: ``prompt`` の末尾へ配置する。
    - ``placement="inline"``: ``inline_anchor`` (既定 ``<!-- END_DATA -->``) が ``prompt`` 内に
      存在すればその直前へ挿入し、無ければ末尾へ配置する。
    """
    if placement not in ("suffix", "inline"):
        raise ValueError(f"unsupported placement={placement!r}; 'prefix' is forbidden")
    cleaned = card.strip()
    if not cleaned:
        return prompt
    if placement == "inline":
        anchor = inline_anchor or "<!-- END_DATA -->"
        idx = prompt.find(anchor)
        if idx >= 0:
            head = prompt[:idx].rstrip()
            tail = prompt[idx:]
            return f"{head}\n\n{cleaned}\n\n{tail}"
    return f"{prompt.rstrip()}\n\n{cleaned}"
