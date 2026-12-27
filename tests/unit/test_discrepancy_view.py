"""相違欄の表示用の振り分け (不在の行を不明点へ) の単体テスト。"""

from __future__ import annotations

import pytest

from src.eventnews.anchored_generator import PROMPT_VERSION_V8, PROMPT_VERSION_V9_SLIM
from src.eventnews.discrepancy_view import ABSENCE_BY_SOURCE_INDEX_VERSIONS, split_absence_rows

CONFLICT = {"text": "件数が食い違う。", "source_index": 2, "paragraph": 1}
ABSENCE = {"text": "どの記事も侵入経路を特定していない。", "source_index": 0, "paragraph": 1}


def test_moves_absence_rows_to_unknowns_for_v9_slim() -> None:
    # Arrange
    body = {"discrepancies": [CONFLICT, ABSENCE], "unknowns": ["攻撃者の身元"]}

    # Act
    conflicts, unknowns = split_absence_rows("eventnews-v9-slim", body)

    # Assert
    assert conflicts == [CONFLICT]
    assert unknowns == ["攻撃者の身元", "どの記事も侵入経路を特定していない。"]


def test_does_not_repeat_text_already_listed_as_unknown() -> None:
    # Arrange
    body = {"discrepancies": [ABSENCE, ABSENCE], "unknowns": [ABSENCE["text"]]}

    # Act
    conflicts, unknowns = split_absence_rows("eventnews-v8", body)

    # Assert
    assert conflicts == []
    assert unknowns == [ABSENCE["text"]]


def test_legacy_rows_shown_when_flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """v7 以前は出典の番号が任意で、旗 1 のとき保存どおり返す。"""
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "1")
    legacy = {"text": "ある媒体は 2.7、別の媒体は 7.6 としている。", "source_index": 0}
    body = {"discrepancies": [legacy], "unknowns": ["未確認の点。"]}

    conflicts, unknowns = split_absence_rows("eventnews-v6", body)

    assert conflicts == [legacy]
    assert unknowns == ["未確認の点。"]


def test_legacy_rows_hidden_when_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """旗 0 (既定) の間は v7 以前の食い違い行を出典 0/1 とも隠し、不明点は保つ。"""
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "0")
    body = {
        "discrepancies": [
            {"text": "出典 0 の行。", "source_index": 0},
            {"text": "出典 1 の行。", "source_index": 1},
        ],
        "unknowns": ["未確認の点。"],
    }

    conflicts, unknowns = split_absence_rows("eventnews-v7", body)

    assert conflicts == []
    assert unknowns == ["未確認の点。"]


def test_v9_slim_unaffected_by_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "0")
    body = {"discrepancies": [CONFLICT, ABSENCE], "unknowns": ["攻撃者の身元"]}

    conflicts, unknowns = split_absence_rows("eventnews-v9-slim", body)

    assert conflicts == [CONFLICT]
    assert unknowns == ["攻撃者の身元", ABSENCE["text"]]


def test_handles_missing_keys_and_does_not_mutate_input() -> None:
    # Arrange
    body: dict[str, object] = {"discrepancies": [ABSENCE]}

    # Act
    conflicts, unknowns = split_absence_rows("eventnews-v9-slim", body)

    # Assert
    assert conflicts == []
    assert unknowns == [ABSENCE["text"]]
    assert body == {"discrepancies": [ABSENCE]}
    assert split_absence_rows("eventnews-v9-slim", {}) == ([], [])


def test_target_versions_match_the_generator_constants() -> None:
    assert (
        frozenset({PROMPT_VERSION_V8, PROMPT_VERSION_V9_SLIM}) == ABSENCE_BY_SOURCE_INDEX_VERSIONS
    )


def test_both_detail_apis_route_discrepancies_through_the_split() -> None:
    """運用画面と公開面の詳細 API が同じ振り分けを通す (片方だけ直す事故を防ぐ)。"""
    import inspect

    from src.ui.api import eventnews, public_news

    for module in (eventnews, public_news):
        source = inspect.getsource(module)
        assert "split_absence_rows(" in source
        assert 'body.get("discrepancies"' not in source
