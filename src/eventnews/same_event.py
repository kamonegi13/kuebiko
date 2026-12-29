"""同一事象の判定と集約ヘルパ (M9a / AN-01 / AN-04 / AN-09)。

「2 つの記事が同じ出来事か」に関わる共有関数を 1 か所に置く:
- ``victims_conflict``: 被害組織の食い違い判定 (投稿直前 dedup / 続報検出)
- ``count_events``: 記事 id 列 → 事象の根の異なり数
- ``cap_per_event``: 順序と媒体多様性を保ちつつ 1 事象あたりの記事数を上限に抑える
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING

from src.cti.dedup_v2 import org_keys

if TYPE_CHECKING:
    from src.kb.resolver import KnowledgeResolver

#: 部分文字列による同一視を許す短い側の最小文字数
_MIN_CONTAINMENT_LEN = 4


def _keys_overlap(a: str, b: str) -> bool:
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    return len(shorter) >= _MIN_CONTAINMENT_LEN and shorter in longer


def victims_conflict(
    new: Sequence[str],
    prior: Sequence[str],
    *,
    kb: KnowledgeResolver | None = None,
) -> bool:
    """両方に被害組織があり、``org_keys`` が 1 つも重ならないとき ``True``。

    片方の鍵が他方の鍵の部分文字列 (短い側が 4 文字以上) なら重なりとみなす。
    片方でも被害組織が空なら ``False`` (情報が無いだけでは食い違いとしない)。
    消費者 #4 (`KB_ORG_ALIAS_MERGE`): `same_entity` のみ同一扱い (`related_org` 不可)。
    """
    new_keys = org_keys(new)
    prior_keys = org_keys(prior)
    if not new_keys or not prior_keys:
        return False
    if any(_keys_overlap(a, b) for a in new_keys for b in prior_keys):
        return False
    if kb is not None:
        from src.kb.flags import emit_kb_shadow, kb_org_alias_merge_mode

        mode = kb_org_alias_merge_mode()
        if mode != "0":
            same = any(kb.same_entity(a, b)[0] for a in new for b in prior if a and b)
            if same:
                if mode == "shadow":
                    emit_kb_shadow("org_alias_merge", surface="victims_conflict", same_entity=True)
                    return True
                return False
    return True


def count_events(article_ids: Sequence[str], roots: Mapping[str, str]) -> int:
    """記事 id 列の事象の異なり数 (事象に属さない記事は単独 1 事象と数える)。"""
    return len({roots.get(aid, aid) for aid in article_ids})


def cap_per_event[T](
    rows: Sequence[T],
    roots: Mapping[str, str],
    *,
    per_event: int,
    article_id: Callable[[T], str],
    source: Callable[[T], str],
) -> list[T]:
    """順序を保ち、1 事象から ``per_event`` 件まで残す。

    同じ事象の中では未出の ``source`` を先に採り、余った枠は元の順で埋める。
    ``per_event <= 0`` は無制限 (元の並びをそのまま返す)。
    """
    if per_event <= 0:
        return list(rows)
    by_event: dict[str, list[int]] = defaultdict(list)
    for idx, row in enumerate(rows):
        aid = article_id(row)
        by_event[roots.get(aid, aid)].append(idx)

    keep: set[int] = set()
    for indices in by_event.values():
        if len(indices) <= per_event:
            keep.update(indices)
            continue
        seen_sources: set[str] = set()
        chosen: list[int] = []
        deferred: list[int] = []
        for idx in indices:
            src = (source(rows[idx]) or "").strip().casefold()
            if src and src not in seen_sources:
                seen_sources.add(src)
                chosen.append(idx)
                if len(chosen) == per_event:
                    break
            else:
                deferred.append(idx)
        if len(chosen) < per_event:
            chosen.extend(deferred[: per_event - len(chosen)])
        keep.update(chosen)

    return [row for idx, row in enumerate(rows) if idx in keep]


__all__ = ["cap_per_event", "count_events", "victims_conflict"]
