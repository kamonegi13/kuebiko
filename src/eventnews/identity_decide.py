# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の判定を 1 か所に (2026-11-28、docs/eventnews_grouping_redesign.md §3.1)。

毎時の参加 (候補の記事 × 事象のメンバー) と統合 (吸収側の事象のメンバー × 統合先のメンバー) が**同じ関数**を通る。
今は経路ごとに関門がずれている (毎時は ML + quorum、統合は ML + 焦点・ハブ・閉包、§2.4)。

判定は「**承認を要する**」形: 判定する組 (両側とも結合してよい範囲の記事、cos の上位 ``top_k``) の
P(同一) の最大が τ 以上のときだけ結ぶ。拒否権の形 (最大 < τ で拒む) は 11-28 の再現で効かなかった (§2.5)。
範囲が「別々の事案を並べる / 特定の事案なし」の記事は結合の相手にも錨にもしない (§3.2、``article_scope``)。

この module は純粋ロジック (DB・LLM 非依存)。確率は呼び手が ``select_pairs`` の組に当てて渡す。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from src.eventnews.article_scope import ArticleScope, is_joinable

#: 判定する組の上限 (片側 × 相手側の組のうち cos の上位)
DEFAULT_TOP_K = 8

REASON_APPROVED = "approved"
REASON_BELOW_TAU = "below_tau"
REASON_SCOPE_EXCLUDED = "scope_excluded"
REASON_NO_ANCHOR = "no_anchor"
REASON_NO_SCORE = "no_score"

Pair = tuple[str, str]


@dataclass(frozen=True)
class Decision:
    """1 つの判定 (記事 → 事象、または事象 → 事象)。"""

    join: bool
    reason: str
    p_max: float | None = None
    best_pair: Pair | None = None
    #: 判定した組 (確率のあった組) の数 / 選んだ組の数
    n_scored: int = 0
    n_selected: int = 0

    @property
    def complete(self) -> bool:
        """選んだ組の全部に確率があったか (影の記録で、予算切れの判定を分けるため)。"""
        return self.n_selected > 0 and self.n_scored == self.n_selected


def _joinable(ids: Sequence[str], scopes: Mapping[str, ArticleScope]) -> list[str]:
    return [a for a in ids if is_joinable(scopes.get(a))]


def select_pairs(
    left: Sequence[str],
    right: Sequence[str],
    *,
    cos_of: Callable[[str, str], float],
    scopes: Mapping[str, ArticleScope],
    top_k: int = DEFAULT_TOP_K,
) -> list[Pair]:
    """判定する組: 両側とも結合してよい記事の組のうち cos の上位 ``top_k`` (同じ記事どうしは除く)。

    並びは左の記事ごとにまとめる (同じ新しい記事の問いを続けて当てると先頭の KV を使い回せる)。
    """
    lj, rj = _joinable(left, scopes), _joinable(right, scopes)
    pairs = [(a, b) for a in lj for b in rj if a != b]
    pairs.sort(key=lambda p: (-cos_of(*p), p))
    chosen = pairs[: max(0, top_k)]
    order = {a: i for i, a in enumerate(left)}
    return sorted(chosen, key=lambda p: (order.get(p[0], 0), -cos_of(*p), p))


def decide(
    left: Sequence[str],
    right: Sequence[str],
    *,
    cos_of: Callable[[str, str], float],
    p_same_of: Callable[[str, str], float | None],
    scopes: Mapping[str, ArticleScope],
    tau: float,
    top_k: int = DEFAULT_TOP_K,
) -> Decision:
    """左 (候補の記事 1 件、または吸収側の事象のメンバー) を右 (事象のメンバー) に結ぶか。"""
    if left and not _joinable(left, scopes):
        return Decision(False, REASON_SCOPE_EXCLUDED)
    if not _joinable(right, scopes):
        return Decision(False, REASON_NO_ANCHOR)
    pairs = select_pairs(left, right, cos_of=cos_of, scopes=scopes, top_k=top_k)
    if not pairs:
        return Decision(False, REASON_NO_ANCHOR)
    best: Pair | None = None
    p_max: float | None = None
    scored = 0
    for p in pairs:
        prob = p_same_of(*p)
        if prob is None:
            continue
        scored += 1
        if p_max is None or prob > p_max:
            p_max, best = prob, p
    if p_max is None:
        return Decision(False, REASON_NO_SCORE, n_selected=len(pairs))
    join = p_max >= tau
    return Decision(
        join,
        REASON_APPROVED if join else REASON_BELOW_TAU,
        p_max=p_max,
        best_pair=best,
        n_scored=scored,
        n_selected=len(pairs),
    )
