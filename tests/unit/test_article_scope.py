"""記事の範囲の受け口と仮の実装 (2026-11-28)。"""

from __future__ import annotations

from src.eventnews.article_scope import (
    ArticleScope,
    KindScopeProvider,
    ScopeProvider,
    is_joinable,
)


def test_joinable_excludes_bulletin_multi_and_none_only() -> None:
    assert is_joinable(ArticleScope.SINGLE)
    assert is_joinable(ArticleScope.UNKNOWN)
    assert is_joinable(None)
    # 一括 (1 つの発行元の複数の項目) は包含と同じく結合にも錨にも使わない (定義 §1.3、11-28)
    assert not is_joinable(ArticleScope.BULLETIN)
    assert not is_joinable(ArticleScope.MULTI)
    assert not is_joinable(ArticleScope.NONE)


def test_kind_provider_maps_roundup_stats_and_digest() -> None:
    p: ScopeProvider = KindScopeProvider(
        {"a": "roundup", "b": "stats", "c": "breach", "d": "advisory"}, frozenset({"d"})
    )
    got = p.scopes(["a", "b", "c", "d", "e"])
    assert got == {"a": ArticleScope.MULTI, "b": ArticleScope.NONE, "d": ArticleScope.MULTI}


def test_semantic_provider_missing_module_or_record_is_unknown() -> None:
    from src.eventnews.article_scope import SemanticGateScopeProvider

    # 部品が無い (未マージ) か記録が無ければ何も返さない = unknown (結合から外さない)
    assert SemanticGateScopeProvider(object()).scopes(["a"]) == {}


def test_chained_provider_prefers_first_then_falls_back() -> None:
    from src.eventnews.article_scope import ChainedScopeProvider, roundup_only_provider

    class _First:
        def scopes(self, ids):  # type: ignore[no-untyped-def]
            return {"a": ArticleScope.SINGLE}

    p = ChainedScopeProvider(
        _First(), roundup_only_provider({"a": "roundup", "b": "roundup", "c": "stats"})
    )
    assert p.scopes(["a", "b", "c"]) == {"a": ArticleScope.SINGLE, "b": ArticleScope.MULTI}
