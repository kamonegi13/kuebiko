"""DA-01: src.ui.services.estimate_events の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from src.storage.records import ArticleRecord
from src.ui.services.estimate_events import (
    MAX_EVENTS_PER_AXIS,
    collect_judgment_article_ids,
    derive_axis_events,
)


def _art(aid: str, title: str, **axes: Any) -> ArticleRecord:
    return ArticleRecord(
        run_id=1,
        article_id=aid,
        title=title,
        url=f"https://example.test/{aid}",
        status="posted",
        created_at=datetime(2026, 12, 27, tzinfo=UTC),
        **axes,
    )


def test_events_grouped_by_article_axes() -> None:
    articles = {
        "a1": _art("a1", "電力網への侵入", pmesii_i_infra=True, pmesii_i_cyber=True),
        "a2": _art("a2", "輸出規制の強化", pmesii_p=True, pmesii_e=True),
    }
    judgments: list[dict[str, Any]] = [
        {
            "id": "s-1",
            "claim": "重要インフラ標的の活動が継続",
            "evidence": [
                {"article_id": "a1", "excerpt": "本文抜粋は使わない"},
                {"article_id": "missing"},
            ],
        },
        {
            "id": "s-2",
            "claim": "同一記事の重複参照と経済圧力",
            "evidence": [
                {"article_id": "a1"},
                {"article_id": "a2"},
            ],
        },
    ]

    result = derive_axis_events(judgments, articles)

    assert set(result) == {"I-infra", "I-cyber", "P", "E"}
    assert result["I-infra"] == [
        {
            "label": "電力網への侵入",
            "summary": "重要インフラ標的の活動が継続",
            "article_ids": ["a1"],
        }
    ]
    assert result["I-cyber"] == [
        {
            "label": "電力網への侵入",
            "summary": "重要インフラ標的の活動が継続",
            "article_ids": ["a1"],
        }
    ]
    assert result["P"] == [
        {
            "label": "輸出規制の強化",
            "summary": "同一記事の重複参照と経済圧力",
            "article_ids": ["a2"],
        }
    ]
    assert collect_judgment_article_ids(judgments) == ["a1", "a2", "missing"]


def test_empty_when_no_judgments() -> None:
    articles = {"a1": _art("a1", "見出し", pmesii_p=True)}
    assert derive_axis_events([], articles) == {}


def test_caps_events_per_axis_at_max() -> None:
    articles = {
        f"a{i}": _art(f"a{i}", f"記事 {i}", pmesii_i_cyber=True)
        for i in range(MAX_EVENTS_PER_AXIS + 3)
    }
    judgments = [
        {"claim": "判定", "evidence": [{"article_id": f"a{i}"} for i in range(len(articles))]}
    ]
    result = derive_axis_events(judgments, articles)
    assert len(result["I-cyber"]) == MAX_EVENTS_PER_AXIS
