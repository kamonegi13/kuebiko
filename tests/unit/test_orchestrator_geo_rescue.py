"""DA-02 / JB-14: 地政学の救済で geo_rescue_shadow を記録しないことを固定するテスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import jinja2
import pytest

from src.config_loader import AppConfig, PipelineConfig, ProcessorConfig, SourceConfig
from src.pipeline.orchestrator import run_pipeline
from src.tools.article_model import Article
from src.tools.content_extractor import ExtractionResult
from src.tools.llm_client import LLMResponse


async def test_run_does_not_record_shadow_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    """run_pipeline が geo_rescue_shadow 系の repo メソッドを呼ばない。"""
    monkeypatch.setenv("GEO_RESCUE_V2", "0")
    article = Article(
        id="geo-1",
        title="Taiwan Strait naval drills escalate",
        url="https://example.invalid/geo-1",
        published=datetime(2026, 12, 27, tzinfo=UTC),
        feed_title="Test Wire",
        feed_url="https://example.invalid/rss.xml",
        summary_html="<p>Naval forces conducted large-scale drills near Taiwan Strait.</p>",
    )

    source = AsyncMock()
    source.fetch = AsyncMock(return_value=[article])
    source.mark_as_read = AsyncMock(return_value=0)
    source.last_fetch_health = lambda: []

    extractor = AsyncMock()
    extractor.extract = AsyncMock(
        return_value=ExtractionResult(url=article.url, text="Naval drills.", success=True)
    )

    triage_llm = AsyncMock()
    triage_llm.model = "mock-fast"
    triage_llm.generate = AsyncMock(
        return_value=LLMResponse(
            text='{"importance": "low", "reason": "地政学・軍事の一般報道"}',
            model="mock-fast",
        )
    )

    rescue_llm = AsyncMock()
    rescue_llm.model = "mock-rescue"
    rescue_llm.generate = AsyncMock(
        return_value=LLMResponse(
            text='{"importance": "low", "reason": "対象外"}',
            model="mock-rescue",
        )
    )

    repo = MagicMock()
    repo.filter_seen_and_touch = MagicMock(side_effect=lambda urls: set())
    repo.mark_url_seen = MagicMock()
    repo.record_triage_rejections = MagicMock(return_value=1)
    repo.record_geo_rescue_shadow = MagicMock()
    repo.record_geo_rescue_learned = MagicMock()

    pipeline = PipelineConfig(
        name="direct-rss-fetch",
        source=SourceConfig(type="rss"),
        processor=ProcessorConfig(
            triage_enabled=True,
            triage_keep_importance=("high", "medium"),
            triage_max_keep=10,
        ),
    )

    await run_pipeline(
        config=AppConfig(),
        pipeline=pipeline,
        source=source,
        extractor=extractor,
        llm=triage_llm,
        triage_llm=triage_llm,
        triage_rescue_llm=rescue_llm,
        publishers={},
        template=jinja2.Template("{{ article.title }}"),
        dry_run=False,
        dedup_repo=repo,
    )

    assert repo.record_geo_rescue_shadow.call_count == 0
    assert repo.record_geo_rescue_learned.call_count == 0
    assert not hasattr(run_pipeline, "_record_geo_rescue_pending")
