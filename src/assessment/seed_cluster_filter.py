"""開設時の seed を claim との名前の関連で絞る (出力監査 11-28 P1、``LEDGER_SEED_CLUSTER_FILTER``)。

検出の塊は「日本の侵害の公表」のように見た目の似た別々の事案を束ね、書き手は塊から 1 件の
事案の claim を書く。開設が塊の全記事を seed にすると、別事案の記事が ACH の根拠・アンカー・
過去文脈に入る (監査で開設時の根拠の 48% が別事案)。ここでは記事の固有の名前
(``name_relevance``、SEED_STRICT・OCCURRENCE_FLOOR と同じ部品) が **claim 自体に** 出る
記事だけを残す。1 件も残らない開設は何も外さない (名前の無い地政学の claim・表記違いを
壊さない)。規則は事前登録 (docs/replay_prereg/ledger_seed_cluster_filter.md) で固定。
``filter_seed_ids`` は純粋関数、``apply_seed_cluster_filter`` が旗と DB の引き当てを持つ。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.assessment.name_relevance import article_names, is_relevant
from src.logging_config import get_logger

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)


@dataclass(frozen=True)
class SeedFilterResult:
    """``kept`` は入力の順を保つ。``fallback`` = 1 件も照合しなかったので何も外さなかった。"""

    kept: tuple[str, ...]
    dropped: tuple[str, ...]
    fallback: bool


def relevant_to_claim(
    claim: str,
    article_id: str,
    titles_by_id: Mapping[str, str],
    entities_by_id: Mapping[str, set[str]] | Mapping[str, frozenset[str]],
) -> bool:
    """記事の固有の名前 (題 + entity) が claim に 1 つでも出るか。"""
    names = article_names(titles_by_id.get(article_id, ""), entities_by_id.get(article_id, set()))
    return is_relevant(names, claim)


def filter_seed_ids(
    claim: str,
    article_ids: Sequence[str],
    titles_by_id: Mapping[str, str],
    entities_by_id: Mapping[str, set[str]] | Mapping[str, frozenset[str]],
) -> SeedFilterResult:
    """claim と名前の関連が無い記事を外す。残りが 0 件なら何も外さない (fallback)。"""
    kept = tuple(
        a for a in article_ids if relevant_to_claim(claim, a, titles_by_id, entities_by_id)
    )
    if not kept:
        return SeedFilterResult(kept=tuple(article_ids), dropped=(), fallback=bool(article_ids))
    kept_set = set(kept)
    return SeedFilterResult(
        kept=kept,
        dropped=tuple(a for a in article_ids if a not in kept_set),
        fallback=False,
    )


@dataclass(frozen=True)
class OpenSeeds:
    """開設に使う根拠の候補 (``expanded`` = 塊 + 拡張、``hist_ids`` = 過去文脈)。"""

    expanded: tuple[str, ...]
    hist_ids: tuple[str, ...]
    dropped: tuple[str, ...] = ()


def _titles_and_entities(
    repo: RunHistoryRepository,
    ids: Sequence[str],
    pool_titles: Mapping[str, str],
    pool_entities: Mapping[str, set[str]],
) -> tuple[dict[str, str], dict[str, set[str]]]:
    """題 (訳した題 + 原題) と entity。プールに無い記事 (過去文脈) は DB から引く。"""
    from src.ui.services.eventnews_hourly_job import _original_titles  # noqa: PLC0415

    ids = list(dict.fromkeys(ids))
    originals = _original_titles(repo, ids)
    missing = [a for a in ids if a not in pool_titles]
    recs = repo.get_articles_by_ids(missing) if missing else {}
    titles = {
        a: f"{pool_titles.get(a) or (recs[a].title if a in recs else '')} "
        f"{originals.get(a, '')}".strip()
        for a in ids
    }
    lacking = [a for a in ids if a not in pool_entities]
    extra = repo.entity_keys_for_articles(lacking) if lacking else {}
    ents = {a: set(pool_entities.get(a) or extra.get(a) or set()) for a in ids}
    return titles, ents


def apply_seed_cluster_filter(
    *,
    mode: str,
    repo: RunHistoryRepository,
    claim: str,
    expanded: Sequence[str],
    hist_ids: Sequence[str],
    pool_titles: Mapping[str, str],
    pool_entities: Mapping[str, set[str]],
    situation_ref: str = "",
) -> OpenSeeds:
    """``LEDGER_SEED_CLUSTER_FILTER``。off = 入力のまま / shadow = 入力のまま + ログ / on = 絞る。

    ``expanded`` で 1 件も照合しなければ (fallback) 過去文脈も絞らない。計算の失敗は入力のまま。
    """
    same = OpenSeeds(expanded=tuple(expanded), hist_ids=tuple(hist_ids))
    if mode == "off" or not expanded:
        return same
    try:
        titles, ents = _titles_and_entities(
            repo, [*expanded, *hist_ids], pool_titles, pool_entities
        )
        res = filter_seed_ids(claim, expanded, titles, ents)
        hist = (
            tuple(hist_ids)
            if res.fallback
            else tuple(a for a in hist_ids if relevant_to_claim(claim, a, titles, ents))
        )
    except Exception as e:  # noqa: BLE001 — 旗の計算の失敗で台帳の run を止めない
        _log.warning("ledger_seed_cluster_filter_failed", error=type(e).__name__)
        return same
    dropped = (*res.dropped, *(a for a in hist_ids if a not in set(hist)))
    if mode == "shadow":
        if dropped or res.fallback:
            _log.info(
                "ledger_seed_cluster_filter_shadow",
                situation=situation_ref,
                candidates=len(expanded) + len(hist_ids),
                dropped=len(dropped),
                fallback=res.fallback,
                dropped_ids=sorted(dropped)[:20],
            )
        return same
    return OpenSeeds(expanded=res.kept, hist_ids=hist, dropped=tuple(dropped))
