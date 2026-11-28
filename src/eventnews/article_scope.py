# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""記事の範囲 (scope) の受け口 (2026-11-28、群化の再設計 §3.2)。

範囲 = 記事が 1 件の事案を報じるか (single)、別々の事案を並べるか (multi: 日報・まとめ・複数被害者の一覧・
KEV の一括・複数ベンダーの更新)、特定の事案を持たないか (none: 解説・論説・統計)。群化は multi / none の記事を
結合にも錨にも使わない (決定論、§3.2) — 判定そのものではなく、判定に渡す記事の選別にだけ使う。

⚠ 範囲を記事ごとに意味で判定する共有の部品 (「article scope」の意味の関門) は別の作業 (``feat/semantic-gates``) が
作る。ここは**受け口だけ**を決め、作られるまでは既存の決定論の印 (まとめ記事の種別・日報の形) から読む仮の実装
``KindScopeProvider`` を置く。仮の実装は「並べる」を取りこぼす (今の種別は包含の 39% しか拾わない、
docs/eventnews_sameness_cues.md §3.2) が、誤って single を multi にはしにくい。本物の部品は ``ScopeProvider``
を満たせば差し替えられる。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Protocol


class ArticleScope(StrEnum):
    SINGLE = "single"
    MULTI = "multi"
    NONE = "none"
    #: 判定できない・判定していない (群化は single と同じに扱う = 今の挙動を変えない)
    UNKNOWN = "unknown"


#: 問いの欄の行に出す表示 (unknown は出さない)
SCOPE_LABELS_JA: Mapping[ArticleScope, str] = {
    ArticleScope.SINGLE: "1 件の事案",
    ArticleScope.MULTI: "別々の事案を並べる",
    ArticleScope.NONE: "特定の事案なし",
}

#: 結合・錨から外す範囲
EXCLUDED_SCOPES: frozenset[ArticleScope] = frozenset({ArticleScope.MULTI, ArticleScope.NONE})


def is_joinable(scope: ArticleScope | None) -> bool:
    """結合の相手・錨にしてよいか (unknown・None は今の挙動のまま可)。"""
    return scope not in EXCLUDED_SCOPES


class ScopeProvider(Protocol):
    """記事 id → 範囲。返さない記事は unknown とみなす。"""

    def scopes(self, article_ids: Sequence[str]) -> Mapping[str, ArticleScope]: ...


#: 仮の実装の写像 (記事の種別 = ``event_kind`` の値 → 範囲)。stats は「特定の事案なし」に寄せる
_KIND_TO_SCOPE: Mapping[str, ArticleScope] = {
    "roundup": ArticleScope.MULTI,
    "stats": ArticleScope.NONE,
}


class KindScopeProvider:
    """仮の実装: 記事の種別 (roundup → multi・stats → none) と日報の形 (→ multi)。それ以外は unknown。"""

    def __init__(self, kinds: Mapping[str, str], digests: frozenset[str] = frozenset()) -> None:
        self._kinds = dict(kinds)
        self._digests = digests

    def scopes(self, article_ids: Sequence[str]) -> Mapping[str, ArticleScope]:
        out: dict[str, ArticleScope] = {}
        for aid in article_ids:
            if aid in self._digests:
                out[aid] = ArticleScope.MULTI
                continue
            scope = _KIND_TO_SCOPE.get(self._kinds.get(aid, ""))
            if scope is not None:
                out[aid] = scope
        return out
