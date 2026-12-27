"""Tests for orchestrator webhook-missing safeguards (JB-18)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import jinja2
import pytest

from src.config_loader import (
    AppConfig,
    PipelineConfig,
    ProcessorConfig,
    SourceConfig,
)
from src.main import SummaryOutput, run_pipeline
from src.storage.records import RunRecord
from src.storage.run_history import RunHistoryRepository
from src.tools.article_model import Article
from src.tools.content_extractor import ExtractionResult
from src.tools.url_normalizer import url_hash


@pytest.fixture(autouse=True)
def _stub_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.pipeline.briefing.probe_choice", AsyncMock(return_value=None))
    monkeypatch.setattr("src.pipeline.dedup_pair_probe.probe_choice", AsyncMock(return_value=None))


def _make_article(article_id: str = "art-1", url: str = "https://example.com/1") -> Article:
    return Article(
        id=article_id,
        title="Major vendor security advisory for CVE-2026-9999",
        url=url,
        summary_html="<p>Detailed advisory text describing active exploitation.</p>",
        author="Author",
        published=datetime(2026, 12, 27, 0, 0, tzinfo=UTC),
        feed_title="Feed",
        feed_url="https://example.com/feed",
    )


def _make_summary() -> SummaryOutput:
    return SummaryOutput(
        title_ja="重大な脆弱性 CVE-2026-9999 の悪用を確認",
        bluf="重大な脆弱性の悪用が確認された。",
        importance="high",
        category="vuln",
        summary="詳細な要約本文。" * 10,
        iocs=["1.2.3.4"],
        mitre_techniques=["T1190"],
        analyst_note="",
    )


def _make_config() -> AppConfig:
    return AppConfig(ollama_base_url="http://127.0.0.1:9")


def _make_pipeline() -> PipelineConfig:
    return PipelineConfig(
        name="direct-rss-fetch",
        source=SourceConfig(type="rss", max_articles=5),
        processor=ProcessorConfig(),
    )


def _make_template() -> jinja2.Template:
    env = jinja2.Environment(
        loader=jinja2.DictLoader({"briefing/summarizer.j2": "{{ article.title }}\n{{ body }}"}),
        autoescape=False,
        undefined=jinja2.StrictUndefined,
    )
    return env.get_template("briefing/summarizer.j2")


def _make_llm() -> AsyncMock:
    llm = AsyncMock()
    llm.model = "test-model"

    async def _gen(*args: Any, **kwargs: Any) -> Any:
        schema = kwargs.get("schema") or (args[2] if len(args) > 2 else None)
        if schema is SummaryOutput:
            return _make_summary()
        return MagicMock(confidence="high", items=[], verified=[], decisions=[])

    llm.generate_structured.side_effect = _gen
    return llm


def _make_source(art: Article) -> MagicMock:
    source = MagicMock()
    source.fetch = AsyncMock(return_value=[art])
    source.last_fetch_health = lambda: []
    return source


@pytest.mark.asyncio
async def test_web_only_channel_without_publisher_is_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "run_history.db")
    run_id = repo.start_run(
        RunRecord(
            started_at=datetime.now(UTC),
            pipeline="direct-rss-fetch",
            dry_run=False,
            triggered_by="scheduler",
            status="running",
        )
    )
    art = _make_article("art-webonly", "https://example.com/webonly")
    source = _make_source(art)
    extractor = AsyncMock()
    extractor.extract.return_value = ExtractionResult(
        url=art.url, title=art.title, text="extracted body " * 40, language="en", success=True
    )
    llm = _make_llm()

    # Every channel configured as push=False (web-only), publishers={}
    monkeypatch.setattr(
        "src.pipeline.orchestrator.push_map",
        lambda: {
            "alert": False,
            "brief": False,
            "watch": False,
            "vuln": False,
            "japan_watch": False,
        },
    )
    monkeypatch.setattr("src.pipeline.orchestrator.fallback_map", lambda: {})
    monkeypatch.setattr(
        "src.pipeline.orchestrator.maybe_demote_alert", AsyncMock(return_value=None)
    )

    res = await run_pipeline(
        config=_make_config(),
        pipeline=_make_pipeline(),
        source=source,
        extractor=extractor,
        llm=llm,
        publishers={},
        template=_make_template(),
        dry_run=False,
        dedup_repo=repo,
        run_id=run_id,
    )
    assert res.errors == []
    assert repo.is_url_seen(url_hash(art.url))
    arts = repo.list_articles(limit=10)
    assert len(arts) == 1
    assert arts[0].status == "posted"


@pytest.mark.asyncio
async def test_no_webhooks_keeps_articles_unseen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "run_history.db")
    run_id = repo.start_run(
        RunRecord(
            started_at=datetime.now(UTC),
            pipeline="direct-rss-fetch",
            dry_run=False,
            triggered_by="scheduler",
            status="running",
        )
    )
    art = _make_article("art-push", "https://example.com/push-item")
    source = _make_source(art)
    extractor = AsyncMock()
    extractor.extract.return_value = ExtractionResult(
        url=art.url, title=art.title, text="extracted body " * 40, language="en", success=True
    )
    llm = _make_llm()

    monkeypatch.setattr(
        "src.pipeline.orchestrator.push_map",
        lambda: {"alert": True, "brief": True, "watch": True, "vuln": True, "japan_watch": True},
    )
    monkeypatch.setattr("src.pipeline.orchestrator.fallback_map", lambda: {})
    monkeypatch.setattr(
        "src.pipeline.orchestrator.maybe_demote_alert", AsyncMock(return_value=None)
    )

    res = await run_pipeline(
        config=_make_config(),
        pipeline=_make_pipeline(),
        source=source,
        extractor=extractor,
        llm=llm,
        publishers={},
        template=_make_template(),
        dry_run=False,
        dedup_repo=repo,
        run_id=run_id,
    )
    assert res.errors == ["no webhooks configured"]
    assert res.posted == 0
    # Must NOT mark URL as seen so next run can re-fetch and deliver
    assert not repo.is_url_seen(url_hash(art.url))
    # Must NOT mark any article post_failed
    arts = repo.list_articles(limit=10)
    assert all(a.status != "post_failed" for a in arts)
