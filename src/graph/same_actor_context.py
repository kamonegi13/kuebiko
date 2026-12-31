"""P3-01: 正規化アクター履歴 (EDGE_SAME_ACTOR 限定) の有界文脈生成と接地テキスト抽出。

設計: docs/design/north_star_master/03_detail_phase2_3_4_models_and_convergence.md §2.1
- 精度 96.7% (E2 検証済) の ``EDGE_SAME_ACTOR`` のみを許容し、``incident`` / ``lineage`` 等の
  未検証・低精度エッジは一切注入しない。
- 最大 8 本・最大 500 字 (概算 <= 250 tok) の有界スロットに収め、空履歴時は空文字を返す。
- ``pattern_gates.py`` / ``overall_gates.py`` へ渡す ``graph_edge_grounding_texts`` は
  ``grounding_violation`` の固有名詞・数値照合のみを許容し、経路語・頻度語 (``wording_violation``)
  は一切緩めない。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal

from src.eventnews.relations import DerivedRelation
from src.graph.edge_tiers import EDGE_SAME_ACTOR, edge_type_of
from src.tools import env

FLAG_ENV: Final[str] = "SYNTHESIS_GRAPH_SAME_ACTOR"
MAX_EDGES: Final[int] = 8
MAX_CHARS: Final[int] = 500
DEFAULT_RELATION_DAYS: Final[int] = 90
BLOCK_HEADING: Final[str] = "## 同アクターの過去事象 (最大 8 件・参考履歴)"


def same_actor_context_enabled() -> bool:
    """``SYNTHESIS_GRAPH_SAME_ACTOR=1`` のときのみ Slot 2 注入を有効化する (既定 off)。"""
    return env.flag(FLAG_ENV, "0").strip().lower() in ("1", "true", "on")


@dataclass(frozen=True)
class VerifiedGraphEdge:
    """E2 検証済の同アクター履歴エッジ (``EDGE_SAME_ACTOR`` のみ)。"""

    edge_type: Literal["same_actor"]
    actor_id: str
    actor_name: str
    source_item_id: str
    target_item_id: str
    target_headline: str
    target_reported_at: str
    target_country: str = ""
    target_sector: str = ""
    score: float | None = None

    def __post_init__(self) -> None:
        if self.edge_type != EDGE_SAME_ACTOR:
            raise ValueError(
                f"VerifiedGraphEdge allows only {EDGE_SAME_ACTOR!r}, got {self.edge_type!r}"
            )


def _extract_actor_id(rel: DerivedRelation) -> str:
    for item in rel.basis:
        text = str(item).strip()
        if text.startswith("actor:"):
            return text[len("actor:") :].strip()
    if rel.basis:
        return str(rel.basis[0]).strip()
    return ""


def _parse_score(rel: DerivedRelation) -> float | None:
    raw = rel.extra.get("cos")
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def select_same_actor_edges(
    own_event_ids: Sequence[str],
    relations: Mapping[str, Sequence[DerivedRelation]],
    *,
    headlines: Mapping[str, str],
    reported_at: Mapping[str, str],
    actor_name: Callable[[str], str] | None = None,
    countries: Mapping[str, str] | None = None,
    sectors: Mapping[str, str] | None = None,
    max_edges: int = MAX_EDGES,
) -> tuple[VerifiedGraphEdge, ...]:
    """純粋関数: ``EDGE_SAME_ACTOR`` のみを選別・重複除去し、最大 ``max_edges`` 件を返す。"""
    if max_edges <= 0 or not own_event_ids:
        return ()

    own_set = set(own_event_ids)
    resolve_name = actor_name or (lambda aid: aid)
    country_map = countries or {}
    sector_map = sectors or {}

    candidates: list[VerifiedGraphEdge] = []
    seen: set[tuple[str, str]] = set()
    for src_id in own_event_ids:
        for rel in relations.get(src_id, ()):
            if edge_type_of(rel.rel_type) != EDGE_SAME_ACTOR:
                continue
            target_id = rel.b if rel.a == src_id else rel.a
            if not target_id or target_id in own_set:
                continue
            headline = str(headlines.get(target_id, "")).strip()
            if not headline:
                continue
            actor_id = _extract_actor_id(rel)
            if not actor_id:
                continue
            dedup_key = (actor_id, target_id)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            candidates.append(
                VerifiedGraphEdge(
                    edge_type="same_actor",
                    actor_id=actor_id,
                    actor_name=resolve_name(actor_id),
                    source_item_id=src_id,
                    target_item_id=target_id,
                    target_headline=headline,
                    target_reported_at=str(reported_at.get(target_id, "")).strip()[:10],
                    target_country=str(country_map.get(target_id, "")).strip(),
                    target_sector=str(sector_map.get(target_id, "")).strip(),
                    score=_parse_score(rel),
                )
            )

    candidates.sort(
        key=lambda e: (
            -(e.score if e.score is not None else -1.0),
            e.target_reported_at,
            e.actor_id,
            e.target_item_id,
        )
    )
    # 同一スコア帯では新しい報道を優先するため日付降順で並べ直す
    candidates.sort(
        key=lambda e: (
            e.target_reported_at,
            e.score if e.score is not None else -1.0,
        ),
        reverse=True,
    )
    return tuple(candidates[:max_edges])


def format_same_actor_context(
    edges: Sequence[VerifiedGraphEdge],
    *,
    max_chars: int = MAX_CHARS,
) -> str:
    """Slot 2 注入用の有界テキストを組む (<= max_chars、空履歴なら空文字)。"""
    if not edges or max_chars <= 0:
        return ""
    lines: list[str] = [BLOCK_HEADING]
    total = len(BLOCK_HEADING)
    for edge in edges[:MAX_EDGES]:
        meta_parts = [
            p for p in (edge.target_reported_at, edge.target_country, edge.target_sector) if p
        ]
        meta = f" ({'/'.join(meta_parts)})" if meta_parts else ""
        head = edge.target_headline
        if len(head) > 64:
            head = head[:63].rstrip() + "…"
        line = f"- {edge.actor_name}: {head}{meta}"
        if total + 1 + len(line) > max_chars:
            break
        lines.append(line)
        total += 1 + len(line)
    if len(lines) <= 1:
        return ""
    return "\n".join(lines)


def graph_edge_grounding_texts(edges: Sequence[VerifiedGraphEdge]) -> list[str]:
    """``pattern_gates`` / ``overall_gates`` の ``grounding_violation`` 専用の裏付け文リスト。

    経路語・頻度語 (``wording_violation``) の緩和には一切使わないこと。
    """
    out: list[str] = []
    for edge in edges:
        parts = [edge.actor_name, edge.target_headline]
        if edge.target_country:
            parts.append(edge.target_country)
        if edge.target_sector:
            parts.append(edge.target_sector)
        if edge.target_reported_at:
            parts.append(edge.target_reported_at)
        out.append(" ".join(p for p in parts if p))
    return out


def build_same_actor_edges(
    repo: Any,
    *,
    event_ids: Sequence[str],
    window_end: datetime | None = None,
    relation_days: int = DEFAULT_RELATION_DAYS,
    max_edges: int = MAX_EDGES,
) -> tuple[VerifiedGraphEdge, ...]:
    """DB から ``EDGE_SAME_ACTOR`` のみの検証済エッジを最大 ``max_edges`` 本取得する。"""
    del window_end  # インターフェース整合 (将来窓終端フィルタ拡張用)
    ids = [str(eid) for eid in dict.fromkeys(event_ids) if eid]
    if not ids or max_edges <= 0:
        return ()

    from src.cti.actor_normalizer import load_actor_aliases
    from src.eventnews.relation_features import load_event_features
    from src.eventnews.relations import relations_by_event
    from src.graph.context import _first_reported, _member_fallback

    base = relations_by_event(repo, days=relation_days)
    rels = {ev: list(base.get(ev, ())) for ev in ids}
    others = {
        (r.b if r.a == ev else r.a)
        for ev in ids
        for r in rels.get(ev, ())
        if edge_type_of(r.rel_type) == EDGE_SAME_ACTOR
    } - set(ids)
    if not others:
        return ()

    versions = repo.latest_event_versions(list(others))
    headlines = {k: str(v.headline) for k, v in versions.items() if v.headline}
    fallback = _member_fallback(repo, others - set(headlines))
    headlines.update({k: title for k, (title, _) in fallback.items()})

    first = _first_reported(repo, others)
    reported_at = {k: dt.date().isoformat() for k, dt in first.items()}

    features = {f.item_id: f for f in load_event_features(repo, days=relation_days)}
    countries = {oid: next(iter(features[oid].countries), "") for oid in others if oid in features}
    sectors = {oid: next(iter(features[oid].sectors), "") for oid in others if oid in features}

    aliases = load_actor_aliases()

    def actor_name(aid: str) -> str:
        actor = aliases.by_id(aid)
        return actor.canonical if actor is not None else aid

    return select_same_actor_edges(
        ids,
        rels,
        headlines=headlines,
        reported_at=reported_at,
        actor_name=actor_name,
        countries=countries,
        sectors=sectors,
        max_edges=max_edges,
    )


__all__ = [
    "BLOCK_HEADING",
    "DEFAULT_RELATION_DAYS",
    "FLAG_ENV",
    "MAX_CHARS",
    "MAX_EDGES",
    "VerifiedGraphEdge",
    "build_same_actor_edges",
    "format_same_actor_context",
    "graph_edge_grounding_texts",
    "same_actor_context_enabled",
    "select_same_actor_edges",
]
