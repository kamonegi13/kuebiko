"""IS-01: SUMMARY_TTP_AXIS_FILTER (severity_axes_job.py) の単体テスト。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.storage.run_history import RunHistoryRepository
from src.ui.services.severity_axes_job import (
    SUMMARY_TTP_AXIS_FILTER_ENV,
    apply_ttp_axis_filter,
)


def _seed_article(
    repo: RunHistoryRepository,
    article_id: str,
    *,
    exploitation: str,
    entities: list[tuple[str, str]],
) -> None:
    axes = {
        "scope": "single_org",
        "impact": "none",
        "confirmation": "no_impact_stated",
        "magnitude": "none",
        "exploitation": exploitation,
        "actor": "unknown",
        "target": "general",
    }
    repo.set_severity_axes(article_id, axes, "test-model")
    repo.add_article_entities(article_id, entities)


def test_ttp_filter_off_does_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SUMMARY_TTP_AXIS_FILTER_ENV, "0")
    repo = RunHistoryRepository(db_path=tmp_path / "test.db")
    _seed_article(repo, "a1", exploitation="disclosed_only", entities=[("ttp", "T1190")])

    stats = apply_ttp_axis_filter(repo, ["a1"])
    assert stats == {"checked": 0, "candidates": 0, "dropped": 0}
    assert ("ttp", "T1190") in repo.get_article_entities("a1")


def test_ttp_filter_shadow_keeps_entity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SUMMARY_TTP_AXIS_FILTER_ENV, "shadow")
    repo = RunHistoryRepository(db_path=tmp_path / "test.db")
    _seed_article(
        repo,
        "a-shadow",
        exploitation="disclosed_only",
        entities=[("ttp", "T1190"), ("ttp", "T1059")],
    )
    events: list[tuple[str, dict[str, Any]]] = []

    class _CapLog:
        def info(self, event: str, **kwargs: Any) -> None:
            events.append((event, kwargs))

    monkeypatch.setattr("src.ui.services.severity_axes_job._log", _CapLog())
    stats = apply_ttp_axis_filter(repo, ["a-shadow"])

    assert stats == {"checked": 1, "candidates": 1, "dropped": 0}
    ents = set(repo.get_article_entities("a-shadow"))
    assert ("ttp", "T1190") in ents
    assert ("ttp", "T1059") in ents
    assert events == [("ttp_axis_filter_would_drop", {"article_id": "a-shadow", "mode": "shadow"})]


def test_ttp_filter_drops_only_t1190_for_disclosed_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SUMMARY_TTP_AXIS_FILTER_ENV, "1")
    repo = RunHistoryRepository(db_path=tmp_path / "test.db")
    _seed_article(
        repo,
        "a-disclosed",
        exploitation="disclosed_only",
        entities=[("ttp", "T1190"), ("ttp", "T1059"), ("cve", "CVE-2026-0001")],
    )
    _seed_article(
        repo,
        "a-exploited",
        exploitation="confirmed_exploited",
        entities=[("ttp", "T1190")],
    )
    events: list[tuple[str, dict[str, Any]]] = []

    class _CapLog:
        def info(self, event: str, **kwargs: Any) -> None:
            events.append((event, kwargs))

    monkeypatch.setattr("src.ui.services.severity_axes_job._log", _CapLog())
    stats = apply_ttp_axis_filter(repo, ["a-disclosed", "a-exploited"])

    assert stats == {"checked": 2, "candidates": 1, "dropped": 1}
    disclosed_ents = set(repo.get_article_entities("a-disclosed"))
    assert ("ttp", "T1190") not in disclosed_ents
    assert ("ttp", "T1059") in disclosed_ents
    assert ("cve", "CVE-2026-0001") in disclosed_ents
    assert ("ttp", "T1190") in set(repo.get_article_entities("a-exploited"))
    assert events == [("ttp_axis_filter_would_drop", {"article_id": "a-disclosed", "mode": "1"})]
