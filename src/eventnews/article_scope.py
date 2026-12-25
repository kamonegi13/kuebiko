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

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from enum import StrEnum
from typing import Any, Protocol


class ArticleScope(StrEnum):
    SINGLE = "single"
    BULLETIN = "bulletin"
    MULTI = "multi"
    NONE = "none"
    #: 判定できない・判定していない (群化は single と同じに扱う = 今の挙動を変えない)
    UNKNOWN = "unknown"


#: 問いの欄の行に出す表示 (unknown は出さない)
SCOPE_LABELS_JA: Mapping[ArticleScope, str] = {
    ArticleScope.SINGLE: "1 件の事案",
    ArticleScope.BULLETIN: "1 つの発行元の一括",
    ArticleScope.MULTI: "別々の事案を並べる",
    ArticleScope.NONE: "特定の事案なし",
}

#: 結合・錨から外す範囲
EXCLUDED_SCOPES: frozenset[ArticleScope] = frozenset(
    {ArticleScope.BULLETIN, ArticleScope.MULTI, ArticleScope.NONE}
)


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


class SemanticGateScopeProvider:
    """意味の関門の記録 (``src.semantic_gates.article_scope.lookup_article_scope``、``feat/semantic-gates``) を読む薄い受け口。

    LLM は呼ばない (記録だけを読む)。部品が無い (ブランチがまだ入っていない)・読めない・記録の無い記事は返さない
    (= unknown、結合から外さない)。``src/semantic_gates/`` には手を入れない。
    """

    def __init__(self, repo: object) -> None:
        self._repo = repo

    def scopes(self, article_ids: Sequence[str]) -> Mapping[str, ArticleScope]:
        import importlib

        try:  # 別ブランチの部品なので型に依存しない (未マージでも型検査・実行が通る)
            sg: Any = importlib.import_module("src.semantic_gates.article_scope")
            store_mod: Any = importlib.import_module("src.semantic_gates.store")
        except ImportError:
            return {}
        try:
            got = sg.lookup_article_scope(
                list(article_ids), store=store_mod.DecisionStore(self._repo)
            )
        except Exception:  # noqa: BLE001 — 記録が読めなければ unknown (結合から外さない)
            return {}
        out: dict[str, ArticleScope] = {}
        for aid, decision in got.items():
            code = str(sg.scope_code(decision))
            if code in ("single", "bulletin", "multi", "none"):
                out[aid] = ArticleScope(code)
        return out


class ChainedScopeProvider:
    """前の provider が返した記事はその値、返さなかった記事だけ次の provider に聞く。"""

    def __init__(self, *providers: ScopeProvider) -> None:
        self._providers = providers

    def scopes(self, article_ids: Sequence[str]) -> Mapping[str, ArticleScope]:
        out: dict[str, ArticleScope] = {}
        rest = list(article_ids)
        for p in self._providers:
            if not rest:
                break
            got = p.scopes(rest)
            out.update({a: s for a, s in got.items() if a in set(rest)})
            rest = [a for a in rest if a not in out]
        return out


def roundup_only_provider(kinds: Mapping[str, str]) -> KindScopeProvider:
    """今の本番の規則 (まとめ記事 = 種別 roundup は群化に参加しない) だけを写した仮の provider。"""
    return KindScopeProvider({a: k for a, k in kinds.items() if k == "roundup"})


class _BorrowedConnRepo:
    """既存の開いた DB 接続を閉じずに ``DecisionStore`` へ渡す薄い受け口。"""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        yield self._conn


def lookup_scopes_from_conn(conn: Any, article_ids: Sequence[str]) -> Mapping[str, ArticleScope]:
    """開いた DB 接続から ``article_scope`` 記録をバッチ読取する (LLM 呼出 0、失敗は空)。"""
    if not article_ids:
        return {}
    return SemanticGateScopeProvider(_BorrowedConnRepo(conn)).scopes(article_ids)
