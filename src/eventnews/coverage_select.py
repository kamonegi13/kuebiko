"""大型 event_news (9 記事超) の安全カバレッジ優先選抜 (WF-2-06)。

旗 ``EVENTNEWS_COVERAGE_SELECT=1``（既定 ``0``）かつ有文メンバーが
``PROMPT_MEMBER_CAP`` (8 件) を超えるときにのみ適用する。

5 安全制約:
1. 中心類似度下限 ``>= 0.55`` (埋込 3 件以上利用可能時、不足時のみ緩和)
2. ``original_title`` 込みの ``digest_form.is_digest_article`` まとめ除外 (不足時のみ緩和)
3. 識別子 (CVE/actor/victim_org) 加点上限 ``+3``
4. 前回版 ``prev_source_ids`` / 新規事実寄与 ``contributed_new_facts`` の継続優先
5. 公式/research 不在時のフォールバック (最古の非まとめ記事を第一報枠へ)
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from src.cti.source_basis import classify_source_tier
from src.eventnews import discrepancy_gate
from src.eventnews.digest_form import is_digest_article
from src.eventnews.models import PROMPT_MEMBER_CAP, MemberArticle
from src.logging_config import get_logger
from src.tools import env

_log = get_logger(__name__)

EVENTNEWS_COVERAGE_SELECT_ENV = "EVENTNEWS_COVERAGE_SELECT"
_ON_VALUES = frozenset({"1", "true", "yes", "on"})

CENTROID_COS_MIN = 0.55
IDENTIFIER_BONUS_CAP = 3
_ID_ENTITY_TYPES = frozenset({"cve", "actor", "victim_org"})
_TIER_RANK: dict[str, int] = {"official": 0, "research": 1}
_TIER_OTHER = 2


def eventnews_coverage_select_enabled() -> bool:
    """``EVENTNEWS_COVERAGE_SELECT=1`` のとき安全カバレッジ選抜を有効化 (既定 1、WF-2-13 確定)。"""
    return env.flag(EVENTNEWS_COVERAGE_SELECT_ENV, "1").strip().lower() in _ON_VALUES


@dataclass(frozen=True)
class SelectionContext:
    """大型事象の安全カバレッジ選抜に使う追加文脈 (全欄 optional / fail-open)。"""

    embeddings: Mapping[str, Any] = field(default_factory=dict)
    original_titles: Mapping[str, str] = field(default_factory=dict)
    prev_source_ids: frozenset[str] = frozenset()
    contributed_new_facts: frozenset[str] = frozenset()


def build_selection_context(
    repo: Any,
    item: Any,
    members: Sequence[MemberArticle],
) -> SelectionContext:
    """DB から埋込・原題・前回版 source_ids を一括ロードする (失敗時は各欄空で fail-open)。"""
    ids = [m.article_id for m in members if m.article_id]
    if not ids:
        return SelectionContext()

    embeddings: dict[str, Any] = {}
    try:
        raw_vecs = repo.load_summary_embeddings(ids)
        for aid, raw in raw_vecs.items():
            vec = np.asarray(raw, dtype=np.float32)
            norm = float(np.linalg.norm(vec))
            if norm > 0.0:
                embeddings[aid] = vec / norm
    except Exception as exc:  # noqa: BLE001
        _log.warning("eventnews_cov_embed_failed", error=type(exc).__name__)

    original_titles: dict[str, str] = {}
    try:
        marks = ",".join("?" for _ in ids)
        with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用メタ取得
            rows = conn.execute(
                f"SELECT article_id, original_title FROM articles WHERE article_id IN ({marks})",
                ids,
            ).fetchall()
        for r in rows:
            t = str(r["original_title"] or "").strip()
            if t:
                original_titles[str(r["article_id"])] = t
    except Exception as exc:  # noqa: BLE001
        _log.warning("eventnews_cov_orig_title_failed", error=type(exc).__name__)

    prev_ids: set[str] = set()
    try:
        latest = getattr(item, "latest_version", None)
        if latest is not None and getattr(latest, "source_ids", None):
            prev_ids.update(str(s) for s in latest.source_ids)
    except Exception:  # noqa: BLE001
        pass

    return SelectionContext(
        embeddings=embeddings,
        original_titles=original_titles,
        prev_source_ids=frozenset(prev_ids),
    )


def _tier_rank(m: MemberArticle) -> int:
    return _TIER_RANK.get(classify_source_tier(m.feed_title, m.feed_url), _TIER_OTHER)


def _member_identifiers(m: MemberArticle) -> frozenset[str]:
    return frozenset(
        f"{t}:{v.lower()}" for t, v in m.entities if t in _ID_ENTITY_TYPES and v.strip()
    )


def _outlet(m: MemberArticle) -> str:
    return discrepancy_gate.normalize_outlet(m.feed_title) or m.host or m.feed_title


def _filter_by_centroid(
    pool: Sequence[MemberArticle],
    embeddings: Mapping[str, Any],
    *,
    cap: int,
) -> list[MemberArticle]:
    vecs = [embeddings[m.article_id] for m in pool if m.article_id in embeddings]
    if len(vecs) < 3:
        return list(pool)
    centroid = np.mean(np.stack(vecs, axis=0), axis=0)
    norm = float(np.linalg.norm(centroid))
    if norm <= 0.0:
        return list(pool)
    centroid = centroid / norm
    kept: list[MemberArticle] = []
    dropped: list[tuple[float, MemberArticle]] = []
    for m in pool:
        v = embeddings.get(m.article_id)
        if v is None:
            kept.append(m)
            continue
        cos = float(np.dot(v, centroid))
        if cos >= CENTROID_COS_MIN:
            kept.append(m)
        else:
            dropped.append((cos, m))
    if len(kept) < cap and dropped:
        dropped.sort(key=lambda pair: pair[0], reverse=True)
        kept.extend(m for _cos, m in dropped[: cap - len(kept)])
    return kept


def select_members_coverage(
    members: Sequence[MemberArticle],
    *,
    context: SelectionContext | None = None,
    cap: int = PROMPT_MEMBER_CAP,
) -> tuple[list[MemberArticle], int]:
    """9 記事超の大型事象向けに 5 安全制約つきで最大 ``cap`` 件を選抜する。"""
    ctx = context or SelectionContext()
    textual = [m for m in members if (m.body or m.summary).strip()]
    canonical = sorted(textual, key=lambda m: (_tier_rank(m), m.anchor_ts))
    if len(canonical) <= cap:
        selected = canonical[:cap]
        return selected, len(members) - len(selected)

    # 制約 2: まとめ記事除外 (非まとめが cap 未満のときのみ緩和補完)
    non_digest: list[MemberArticle] = []
    digests: list[MemberArticle] = []
    for m in canonical:
        orig_t = ctx.original_titles.get(m.article_id, "")
        if is_digest_article(m.title, orig_t, m.url, m.body or ""):
            digests.append(m)
        else:
            non_digest.append(m)
    pool = list(non_digest)
    if len(pool) < cap:
        pool.extend(digests[: cap - len(pool)])

    # 制約 1: 中心類似度下限 >= 0.55
    pool = _filter_by_centroid(pool, ctx.embeddings, cap=cap)

    chosen: list[MemberArticle] = []
    chosen_ids: set[str] = set()

    def _add(m: MemberArticle) -> None:
        if m.article_id not in chosen_ids and len(chosen) < cap:
            chosen.append(m)
            chosen_ids.add(m.article_id)

    # 制約 5: 公式/research 第一報 (不在時は最古の非まとめ記事へフォールバック)
    official_pool = [m for m in pool if _tier_rank(m) <= 1]
    if official_pool:
        _add(min(official_pool, key=lambda m: (_tier_rank(m), m.anchor_ts)))
    elif pool:
        _add(min(pool, key=lambda m: m.anchor_ts))

    # 最新続報 1 枠
    remaining = [m for m in pool if m.article_id not in chosen_ids]
    if remaining:
        _add(max(remaining, key=lambda m: (m.anchor_ts, -_tier_rank(m))))

    seen_outlets = {_outlet(m) for m in chosen}
    seen_ids: set[str] = set().union(*(_member_identifiers(m) for m in chosen))

    # 残枠をグリーディにカバレッジ最大化 (制約 3: 識別子加点上限 +3 / 制約 4: 前回継続優先)
    remaining = [m for m in pool if m.article_id not in chosen_ids]
    while remaining and len(chosen) < cap:

        def _score(m: MemberArticle) -> tuple[int, int, object, str]:
            score = 0
            out = _outlet(m)
            if out and out not in seen_outlets:
                score += 3
            new_idents = len(_member_identifiers(m) - seen_ids)
            score += min(IDENTIFIER_BONUS_CAP, new_idents)
            score += 2 - _tier_rank(m)
            if m.article_id in ctx.contributed_new_facts:
                score += 3
            elif m.article_id in ctx.prev_source_ids:
                score += 2
            return (score, -_tier_rank(m), m.anchor_ts, m.article_id)

        best = max(remaining, key=_score)
        _add(best)
        seen_outlets.add(_outlet(best))
        seen_ids.update(_member_identifiers(best))
        remaining = [m for m in remaining if m.article_id != best.article_id]

    selected = [m for m in canonical if m.article_id in chosen_ids]
    return selected, len(members) - len(selected)


def select_for_runner(
    repo: Any,
    item: Any,
    gen_members: Sequence[MemberArticle],
) -> tuple[list[MemberArticle], int, bool]:
    """runner 向け 1 行入口: (selected, omitted, use_preselected) を返す。"""
    from src.eventnews import generator as gen

    if eventnews_coverage_select_enabled() and len(gen_members) > PROMPT_MEMBER_CAP:
        ctx = build_selection_context(repo, item, gen_members)
        selected, omitted = gen.select_members(gen_members, context=ctx)
        return selected, omitted, True
    selected, omitted = gen.select_members(gen_members)
    return selected, omitted, False


async def generate_for_runner(
    selected: Sequence[MemberArticle],
    allowed: str,
    llm: Any,
    *,
    use_cov: bool,
    omitted_cnt: int,
) -> Any:
    """runner 向け生成入口: use_cov 時のみ preselected=True を渡す (旧モック非破壊)。"""
    from src.eventnews import generator as gen

    if use_cov:
        return await gen.generate_draft(
            selected, allowed, llm, preselected=True, omitted_count=omitted_cnt
        )
    return await gen.generate_draft(selected, allowed, llm)
