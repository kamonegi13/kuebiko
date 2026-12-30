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


@pytest.mark.asyncio
async def test_run_axes_stage_does_not_call_fetch_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WF-0a-04: _run_axes_stage が未使用の fetch_published を呼ばないこと。"""
    from src.cti import severity_axes
    from src.synthesis.grounded import detect_ml
    from src.tools import model_tiers
    from src.ui.services import severity_axes_job

    monkeypatch.setattr(severity_axes_job, "hourly_axes_enabled", lambda: True)
    monkeypatch.setattr(severity_axes_job, "pending_articles", lambda repo, cap: [("a1", "T", "S")])
    monkeypatch.setattr(severity_axes_job, "apply_ttp_axis_filter", lambda repo, ids: {})
    monkeypatch.setattr(severity_axes_job, "_record_v2", lambda repo: {})
    monkeypatch.setattr(
        "src.storage.run_history.RunHistoryRepository",
        lambda: RunHistoryRepository(db_path=tmp_path / "axes.db"),
    )

    class _DummyLLM:
        model = "fake-s27"

    monkeypatch.setattr(model_tiers, "build_llm_for", lambda *a, **k: _DummyLLM())
    monkeypatch.setattr(severity_axes, "fetch_bodies", lambda repo, ids: {"a1": "body"})

    def _boom(*_a: Any, **_k: Any) -> dict[str, str]:
        raise AssertionError("fetch_published must not be called")

    monkeypatch.setattr(severity_axes, "fetch_published", _boom)

    seen_kwargs: dict[str, Any] = {}

    async def _fake_ensure_axes(*_a: Any, **kwargs: Any) -> int:
        seen_kwargs.update(kwargs)
        return 1

    monkeypatch.setattr(detect_ml, "ensure_axes", _fake_ensure_axes)

    res = await severity_axes_job._run_axes_stage()
    assert res["saved"] == 1
    assert "published" not in seen_kwargs
