"""Spotlight 候補の事象集約・決定論的多様性選抜・有界 L1 整形 (WF-2-04)。

旗 ``SPOTLIGHT_EVENT_DIVERSE_L1=1``（既定 ``0``）のときだけ有効。
``src/spotlight/generator.py`` の行数上限（800 行）を守りつつ、次を担う:
1. ``PirMatch`` に欠落している列（``event_item_id`` / ``actor`` / ``cve`` /
   ``victim_sector_canonical`` / ``i_infra`` / ``victim_country_iso``）のバッチ取得
2. 同一 ``event_item_id`` の代表 1 件化（公式/research 優先＋最新）と
   ``_KEY_EVENTS_MIN`` (5 件) 未満時の副次記事補完
3. 必須 5 枠＋多様性グリーディ選抜（最大 18 件）
4. 総予算 16,000 字・1 件上限 1,200 字の有界 L1 要約整形（段落/文境界カット）
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from src.cti.source_basis import classify_source_tier
from src.logging_config import get_logger
from src.tools import env
from src.tools.text_budget import cut_at_paragraph

_log = get_logger(__name__)

SPOTLIGHT_EVENT_DIVERSE_L1_ENV = "SPOTLIGHT_EVENT_DIVERSE_L1"
_ON_VALUES = frozenset({"1", "true", "yes", "on"})

SPOTLIGHT_L1_TOTAL_BUDGET = 16_000
SPOTLIGHT_L1_PER_ITEM_MAX = 1_200
SPOTLIGHT_L1_PER_ITEM_MIN = 300
SPOTLIGHT_MAX_CANDIDATES = 18
SPOTLIGHT_MIN_CANDIDATES = 5

_TIER_RANK: dict[str, int] = {"official": 0, "research": 1}
_TIER_OTHER = 2
_IMP_RANK: dict[str, int] = {"critical": 4, "high": 3, "medium": 2, "low": 1}


def spotlight_event_diverse_l1_enabled() -> bool:
    """``SPOTLIGHT_EVENT_DIVERSE_L1=1`` のとき事象集約＋多様性選抜＋有界 L1 を有効化 (既定 1)。"""
    return env.flag(SPOTLIGHT_EVENT_DIVERSE_L1_ENV, "1").strip().lower() in _ON_VALUES


@dataclass(frozen=True)
class SpotlightCandidate:
    """``PirMatch`` に欠落メタを付与した選抜用レコード。"""

    match: Any
    event_item_id: str | None
    actors: frozenset[str]
    cves: frozenset[str]
    victim_sector: str
    victim_country: str
    i_infra: bool
    reliability: str
    event_size: int = 1


def _tier_rank(reliability: str) -> int:
    return _TIER_RANK.get(reliability, _TIER_OTHER)


def _imp_rank(match: Any) -> int:
    raw = str(getattr(match, "importance", "") or "").strip().lower()
    return _IMP_RANK.get(raw, 0)


def _timestamp_of(match: Any) -> str:
    return str(getattr(match, "reported_at", "") or getattr(match, "created_at", "") or "")


def load_spotlight_metadata(
    repo: Any,
    article_ids: Sequence[str],
) -> tuple[
    dict[str, str],
    dict[str, frozenset[str]],
    dict[str, frozenset[str]],
    dict[str, dict[str, Any]],
]:
    """``PirMatch`` 欠落列を 3 種のバッチ読込で取得する (障害時は各々 fail-open 空辞書)。"""
    ids = [a for a in dict.fromkeys(article_ids) if a]
    if not ids:
        return {}, {}, {}, {}

    event_by_aid: dict[str, str] = {}
    try:
        raw_events = repo.event_item_ids_by_article(ids)
        for aid, eids in raw_events.items():
            if eids:
                event_by_aid[aid] = sorted(str(e) for e in eids)[0]
    except Exception as exc:  # noqa: BLE001
        _log.warning("spotlight_event_ids_fetch_failed", error=type(exc).__name__)

    actors_by_aid: dict[str, frozenset[str]] = {}
    cves_by_aid: dict[str, frozenset[str]] = {}
    try:
        raw_actors = repo.entities_for_articles(ids, entity_type="actor")
        actors_by_aid = {aid: frozenset(v) for aid, v in raw_actors.items() if v}
    except Exception as exc:  # noqa: BLE001
        _log.warning("spotlight_actors_fetch_failed", error=type(exc).__name__)
    try:
        raw_cves = repo.entities_for_articles(ids, entity_type="cve")
        cves_by_aid = {aid: frozenset(v) for aid, v in raw_cves.items() if v}
    except Exception as exc:  # noqa: BLE001
        _log.warning("spotlight_cves_fetch_failed", error=type(exc).__name__)

    meta_by_aid: dict[str, dict[str, Any]] = {}
    try:
        marks = ",".join("?" for _ in ids)
        with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用メタ一括取得
            rows = conn.execute(
                f"SELECT article_id, victim_sector_canonical, victim_country_iso, pmesii_i_infra "
                f"FROM articles WHERE article_id IN ({marks})",
                ids,
            ).fetchall()
        for r in rows:
            aid = str(r["article_id"])
            meta_by_aid[aid] = {
                "victim_sector": str(r["victim_sector_canonical"] or "").strip(),
                "victim_country": str(r["victim_country_iso"] or "").strip().upper(),
                "i_infra": bool(r["pmesii_i_infra"]),
            }
    except Exception as exc:  # noqa: BLE001
        _log.warning("spotlight_article_meta_fetch_failed", error=type(exc).__name__)

    return event_by_aid, actors_by_aid, cves_by_aid, meta_by_aid


def build_candidates(
    matches: Sequence[Any],
    *,
    event_by_aid: Mapping[str, str],
    actors_by_aid: Mapping[str, frozenset[str]],
    cves_by_aid: Mapping[str, frozenset[str]],
    meta_by_aid: Mapping[str, Mapping[str, Any]],
) -> list[SpotlightCandidate]:
    """``PirMatch`` 列へ取得済みメタを付与した ``SpotlightCandidate`` 列を構築する。"""
    out: list[SpotlightCandidate] = []
    for m in matches:
        aid = str(m.article_id)
        meta = meta_by_aid.get(aid, {})
        rel = classify_source_tier(m.feed_title or "", getattr(m, "feed_url", "") or "")
        out.append(
            SpotlightCandidate(
                match=m,
                event_item_id=event_by_aid.get(aid),
                actors=actors_by_aid.get(aid, frozenset()),
                cves=cves_by_aid.get(aid, frozenset()),
                victim_sector=str(meta.get("victim_sector", "")),
                victim_country=str(meta.get("victim_country", "")),
                i_infra=bool(meta.get("i_infra", False)),
                reliability=rel,
            )
        )
    return out


def _rep_sort_key(c: SpotlightCandidate) -> tuple[int, int, str, str]:
    """同一事象内の代表優先順: 公式/research 優先 → 重要度降順 → 最新 → article_id。"""
    return (
        -_tier_rank(c.reliability),
        _imp_rank(c.match),
        _timestamp_of(c.match),
        str(c.match.article_id),
    )


def collapse_by_event(
    candidates: Sequence[SpotlightCandidate],
    *,
    min_count: int = SPOTLIGHT_MIN_CANDIDATES,
) -> list[SpotlightCandidate]:
    """同一 ``event_item_id`` を代表 1 件へ集約。``< min_count`` なら副次記事を補完する。"""
    groups: dict[str, list[SpotlightCandidate]] = {}
    singletons: list[SpotlightCandidate] = []
    for c in candidates:
        if c.event_item_id:
            groups.setdefault(c.event_item_id, []).append(c)
        else:
            singletons.append(c)

    reps: list[SpotlightCandidate] = list(singletons)
    secondaries: list[SpotlightCandidate] = []
    for members in groups.values():
        ordered = sorted(members, key=_rep_sort_key, reverse=True)
        best = ordered[0]
        reps.append(
            SpotlightCandidate(
                match=best.match,
                event_item_id=best.event_item_id,
                actors=frozenset().union(*(x.actors for x in ordered)),
                cves=frozenset().union(*(x.cves for x in ordered)),
                victim_sector=best.victim_sector
                or next((x.victim_sector for x in ordered if x.victim_sector), ""),
                victim_country=best.victim_country
                or next((x.victim_country for x in ordered if x.victim_country), ""),
                i_infra=any(x.i_infra for x in ordered),
                reliability=best.reliability,
                event_size=len(ordered),
            )
        )
        secondaries.extend(ordered[1:])

    if len(reps) < min_count and len(candidates) >= min_count:
        secondaries.sort(
            key=lambda c: (
                _imp_rank(c.match),
                -_tier_rank(c.reliability),
                _timestamp_of(c.match),
                str(c.match.article_id),
            ),
            reverse=True,
        )
        need = min_count - len(reps)
        reps.extend(secondaries[:need])

    return reps


def _is_jp_or_ci(c: SpotlightCandidate) -> bool:
    ch = str(getattr(c.match, "posted_channel", "") or "").strip().lower()
    return c.victim_country == "JP" or c.i_infra or ch == "japan_watch"


def _base_priority(c: SpotlightCandidate) -> tuple[int, int, int, str, str]:
    return (
        _imp_rank(c.match),
        -_tier_rank(c.reliability),
        min(c.event_size, 5),
        _timestamp_of(c.match),
        str(c.match.article_id),
    )


def select_diverse_candidates(
    collapsed: Sequence[SpotlightCandidate],
    *,
    max_candidates: int = SPOTLIGHT_MAX_CANDIDATES,
) -> list[SpotlightCandidate]:
    """必須 5 枠＋多様性グリーディ選抜（決定論・最大 ``max_candidates`` 件）。"""
    pool = list(collapsed)
    if len(pool) <= max_candidates:
        return sorted(pool, key=_base_priority, reverse=True)

    chosen: list[SpotlightCandidate] = []
    chosen_ids: set[str] = set()

    def _pick(pred: Any, key_fn: Any = _base_priority) -> None:
        if len(chosen) >= max_candidates:
            return
        eligible = [c for c in pool if str(c.match.article_id) not in chosen_ids and pred(c)]
        if not eligible:
            return
        best = max(eligible, key=key_fn)
        chosen.append(best)
        chosen_ids.add(str(best.match.article_id))

    # 必須 5 枠: (1) 最高重要度×高信頼 (2) 日本/重要インフラ (3) CVE (4) アクター (5) 最新事象
    _pick(lambda c: _tier_rank(c.reliability) <= 1)
    _pick(_is_jp_or_ci)
    _pick(lambda c: bool(c.cves))
    _pick(lambda c: bool(c.actors))
    _pick(lambda _c: True, key_fn=lambda c: (_timestamp_of(c.match), _imp_rank(c.match)))

    seen_actors: set[str] = set().union(*(c.actors for c in chosen))
    seen_cves: set[str] = set().union(*(c.cves for c in chosen))
    seen_sectors: set[str] = {c.victim_sector for c in chosen if c.victim_sector}
    seen_countries: set[str] = {c.victim_country for c in chosen if c.victim_country}

    remaining = [c for c in pool if str(c.match.article_id) not in chosen_ids]
    while remaining and len(chosen) < max_candidates:

        def _gain(c: SpotlightCandidate) -> tuple[int, int, int, str, str]:
            score = 0
            score += min(6, 3 * len(c.actors - seen_actors))
            score += min(6, 3 * len(c.cves - seen_cves))
            if c.victim_sector and c.victim_sector not in seen_sectors:
                score += 2
            if c.victim_country and c.victim_country not in seen_countries:
                score += 2
            if c.i_infra:
                score += 1
            score += _imp_rank(c.match)
            score += 2 - _tier_rank(c.reliability)
            return (
                score,
                _imp_rank(c.match),
                -_tier_rank(c.reliability),
                _timestamp_of(c.match),
                str(c.match.article_id),
            )

        best = max(remaining, key=_gain)
        chosen.append(best)
        chosen_ids.add(str(best.match.article_id))
        seen_actors.update(best.actors)
        seen_cves.update(best.cves)
        if best.victim_sector:
            seen_sectors.add(best.victim_sector)
        if best.victim_country:
            seen_countries.add(best.victim_country)
        remaining = [c for c in remaining if str(c.match.article_id) != str(best.match.article_id)]

    return chosen


def format_bounded_l1_summaries(
    matches: Sequence[Any],
    *,
    total_budget: int = SPOTLIGHT_L1_TOTAL_BUDGET,
    per_item_max: int = SPOTLIGHT_L1_PER_ITEM_MAX,
) -> dict[str, str]:
    """選抜済み記事の要約を総予算 16,000 字・1 件上限 1,200 字で段落/文境界カットする。"""
    if not matches:
        return {}
    per_item = min(
        per_item_max,
        max(SPOTLIGHT_L1_PER_ITEM_MIN, total_budget // len(matches)),
    )
    out: dict[str, str] = {}
    used = 0
    for m in matches:
        raw = str(getattr(m, "summary", "") or "").strip()
        avail = min(per_item, max(0, total_budget - used))
        if not raw or avail <= 0:
            out[str(m.article_id)] = ""
            continue
        clipped, _cut = cut_at_paragraph(raw, avail)
        out[str(m.article_id)] = clipped
        used += len(clipped)
    return out


def select_spotlight_matches(
    matches: Sequence[Any],
    *,
    repo: Any,
    max_candidates: int = SPOTLIGHT_MAX_CANDIDATES,
    min_candidates: int = SPOTLIGHT_MIN_CANDIDATES,
) -> tuple[list[Any], dict[str, str]]:
    """``PirMatch`` 全量から事象集約＋多様性選抜＋有界 L1 要約辞書を返す入口。"""
    ids = [str(m.article_id) for m in matches]
    ev_map, act_map, cve_map, meta_map = load_spotlight_metadata(repo, ids)
    candidates = build_candidates(
        matches,
        event_by_aid=ev_map,
        actors_by_aid=act_map,
        cves_by_aid=cve_map,
        meta_by_aid=meta_map,
    )
    collapsed = collapse_by_event(candidates, min_count=min_candidates)
    selected = select_diverse_candidates(collapsed, max_candidates=max_candidates)
    selected_matches = [c.match for c in selected]
    summaries = format_bounded_l1_summaries(selected_matches)
    return selected_matches, summaries
