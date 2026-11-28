"""開設時の seed の絞り込み (LEDGER_SEED_CLUSTER_FILTER、出力監査 11-28 P1)。"""

from __future__ import annotations

from typing import Any

import pytest

from src.assessment.seed_cluster_filter import apply_seed_cluster_filter, filter_seed_ids

CLAIM = "株式会社アクメ製作所は 11 月 26 日、社内サーバーへの不正アクセスを公表した。"
TITLES = {
    "a1": "アクメ製作所、不正アクセスで顧客情報流出の可能性",
    "a2": "ベータ交通のアプリに不正アクセス",
    "a3": "Gamma Golf の予約サイトに不正アクセス",
}
ENTS: dict[str, set[str]] = {"a2": {"victim_org:ベータ交通"}, "a3": {"victim_org:Gamma Golf"}}


def test_keeps_only_articles_whose_names_appear_in_claim() -> None:
    res = filter_seed_ids(CLAIM, ["a1", "a2", "a3"], TITLES, ENTS)
    assert res.kept == ("a1",)
    assert res.dropped == ("a2", "a3")
    assert res.fallback is False


def test_keeps_all_when_nothing_matches() -> None:
    res = filter_seed_ids("ロシアの活動が続いている。", ["a1", "a2"], TITLES, ENTS)
    assert res.kept == ("a1", "a2")
    assert res.dropped == ()
    assert res.fallback is True


def test_generic_words_alone_do_not_make_relevance() -> None:
    titles = {"x": "不正アクセスで個人情報が流出"}
    res = filter_seed_ids(CLAIM, ["a1", "x"], {**TITLES, **titles}, ENTS)
    assert res.dropped == ("x",)


class _Rec:
    def __init__(self, title: str) -> None:
        self.title = title


class _Repo:
    def get_articles_by_ids(self, ids: list[str]) -> dict[str, Any]:
        return {a: _Rec("アクメ製作所の過去の事案") for a in ids if a == "h1"} | {
            a: _Rec("無関係の過去記事") for a in ids if a == "h2"
        }

    def entity_keys_for_articles(self, ids: list[str]) -> dict[str, set[str]]:
        return {}


@pytest.fixture(autouse=True)
def _no_original_titles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.ui.services.eventnews_hourly_job._original_titles", lambda repo, ids: {}
    )


def _apply(mode: str) -> Any:
    return apply_seed_cluster_filter(
        mode=mode,
        repo=_Repo(),  # type: ignore[arg-type]  # 必要な 2 メソッドだけの代役
        claim=CLAIM,
        expanded=["a1", "a2"],
        hist_ids=["h1", "h2"],
        pool_titles=TITLES,
        pool_entities=ENTS,
    )


def test_on_filters_expanded_and_historical() -> None:
    out = _apply("on")
    assert out.expanded == ("a1",)
    assert out.hist_ids == ("h1",)
    assert set(out.dropped) == {"a2", "h2"}


def test_shadow_and_off_keep_input() -> None:
    for mode in ("shadow", "off"):
        out = _apply(mode)
        assert out.expanded == ("a1", "a2")
        assert out.hist_ids == ("h1", "h2")
        assert out.dropped == ()


def test_failure_keeps_input(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise RuntimeError("x")

    monkeypatch.setattr("src.assessment.seed_cluster_filter.filter_seed_ids", boom)
    out = _apply("on")
    assert out.expanded == ("a1", "a2")
