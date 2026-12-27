"""Tests for src.pipeline.briefing (JB-10)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import jinja2
import pytest

from src.pipeline import briefing
from src.tools.article_model import Article
from src.tools.content_extractor import ExtractionResult
from src.tools.discord_publisher import BriefingMessage


@pytest.mark.asyncio
async def test_denied_short_item_skips_thin_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """JB-10 step 4: short host_blocked / access_denied articles skip _thin_body_probe_reason."""
    probe_called = False
    summarized_reason: str | None = None

    async def _fake_probe(*_args: Any, **_kwargs: Any) -> str | None:
        nonlocal probe_called
        probe_called = True
        return "thin_body_probe"

    async def _fake_summarize(
        article: Article,
        _body: str,
        *_args: Any,
        extraction_failure_reason: str | None = None,
        **_kwargs: Any,
    ) -> BriefingMessage:
        nonlocal summarized_reason
        summarized_reason = extraction_failure_reason
        return BriefingMessage(
            title=article.title,
            bluf="",
            summary="ok",
            importance="high",
            category="breach",
            metadata={"_extraction_failure_reason": extraction_failure_reason},
        )

    monkeypatch.setattr(briefing, "_thin_body_probe_reason", _fake_probe)
    monkeypatch.setattr(briefing, "_summarize_and_build", _fake_summarize)

    class _FakeExtractor:
        async def extract(self, _url: str) -> ExtractionResult:
            return ExtractionResult(
                url=_url,
                text="",
                success=False,
                method="failed",
                failure_reason="host_blocked",
            )

    summary_text = (
        "テスト株式会社は不正アクセスにより顧客情報が流出した可能性があると発表した。"
        "現在、外部専門機関の協力のもと影響範囲と侵入経路の詳細な調査を進めており、"
        "新たな事実が判明次第あらためて公表するとしている。"
    )
    article = Article(
        id="rss:denied-short-1",
        title="テスト株式会社への不正アクセスについて",
        url="https://example.invalid/news/1",
        summary_html=f"<p>{summary_text}</p>",
        published=datetime(2026, 12, 27, 1, 0, tzinfo=UTC),
        feed_title="TestFeed",
        feed_url="https://example.invalid/rss",
    )
    template = jinja2.Template("{{ article.title }}\n{{ body }}")

    msg = await briefing._process_article(
        article,
        _FakeExtractor(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        template,
    )
    assert probe_called is False
    assert summarized_reason == "host_blocked"
    assert msg.metadata.get("_extraction_failure_reason") == "host_blocked"
