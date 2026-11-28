"""記事の範囲の受け口と仮の実装 (2026-11-28)。"""

from __future__ import annotations

from src.eventnews.article_scope import (
    ArticleScope,
    KindScopeProvider,
    ScopeProvider,
    is_joinable,
)


def test_joinable_excludes_multi_and_none_only() -> None:
    assert is_joinable(ArticleScope.SINGLE)
    assert is_joinable(ArticleScope.UNKNOWN)
    assert is_joinable(None)
    assert not is_joinable(ArticleScope.MULTI)
    assert not is_joinable(ArticleScope.NONE)


def test_kind_provider_maps_roundup_stats_and_digest() -> None:
    p: ScopeProvider = KindScopeProvider(
        {"a": "roundup", "b": "stats", "c": "breach", "d": "advisory"}, frozenset({"d"})
    )
    got = p.scopes(["a", "b", "c", "d", "e"])
    assert got == {"a": ArticleScope.MULTI, "b": ArticleScope.NONE, "d": ArticleScope.MULTI}
