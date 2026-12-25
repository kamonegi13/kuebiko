"""サイトの明示の遮断 (「Sorry, you have been blocked」) への対応 (2026-12-25)。

遮断画面を本文と取り違えない・遮断中は触る回数を絞る・RSS の概要で代替する・解除後に取り直す。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from src.pipeline.briefing import _degenerate_body_reason, _resolve_body
from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository
from src.tools.article_model import Article
from src.tools.content_extractor import ContentExtractor, ExtractionResult
from src.tools.host_block import (
    ACCESS_DENIED_REASON,
    HOST_BLOCKED_REASON,
    OPEN_AFTER_BLOCKS,
    PROBE_INTERVAL,
    HostBlockTracker,
    is_access_denied_page,
)

_BLOCK_HTML = (
    "<html><head><title>Attention Required! | Cloudflare</title></head><body>"
    "<h1>Sorry, you have been blocked</h1><h2>You are unable to access example.com</h2>"
    "<p>This website is using a security service to protect itself from online attacks. "
    "The action you just performed triggered the security solution. There are several actions "
    "that could trigger this block including submitting a certain word or phrase, a SQL command "
    "or malformed data.</p></body></html>"
)
_ARTICLE_HTML = (
    "<html><body><article>"
    + "<p>The agency confirmed unauthorized access to its mail system on Friday.</p>" * 20
    + "</article></body></html>"
)
_URL = "https://example.com/a"
_NOW = datetime(2026, 12, 25, 0, 0, tzinfo=UTC)


class _Clock:
    def __init__(self) -> None:
        self.now = _NOW

    def __call__(self) -> datetime:
        return self.now


class _Site:
    """遮断の有無を切り替えられる疑似サイト。"""

    def __init__(self, *, blocked: bool = True, html: str = _BLOCK_HTML) -> None:
        self.blocked = blocked
        self.html = html
        self.calls = 0

    def client(self) -> httpx.AsyncClient:
        def handler(_request: httpx.Request) -> httpx.Response:
            self.calls += 1
            if self.blocked:
                return httpx.Response(403, text=self.html)
            return httpx.Response(200, text=_ARTICLE_HTML)

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _extractor(site: _Site, tracker: HostBlockTracker) -> ContentExtractor:
    """ブラウザ取得も通らない抽出器 (サイトへの接触は site.calls で数える)。"""
    ex = ContentExtractor(client=site.client(), block_tracker=tracker)
    ex._extract_with_playwright = AsyncMock(return_value=None)  # type: ignore[method-assign]
    return ex


async def _open(ex: ContentExtractor) -> list[str | None]:
    return [(await ex.extract(_URL)).failure_reason for _ in range(OPEN_AFTER_BLOCKS)]


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def tracker(tmp_path: Path, clock: _Clock) -> HostBlockTracker:
    return HostBlockTracker(tmp_path / "state.json", clock=clock)


def test_only_explicit_denial_counts_as_blocked() -> None:
    assert is_access_denied_page(_BLOCK_HTML)
    assert not is_access_denied_page("<title>Just a moment...</title>")
    assert not is_access_denied_page("blocked")


@pytest.mark.asyncio
async def test_open_host_is_not_contacted_until_probe_time(
    tracker: HostBlockTracker, clock: _Clock
) -> None:
    site = _Site()
    ex = _extractor(site, tracker)
    # 遮断中とみなすまでは再取得の上限が効く理由で返す (1 記事だけの拒否を毎時叩かない)
    assert await _open(ex) == [ACCESS_DENIED_REASON] * (OPEN_AFTER_BLOCKS - 1) + [
        HOST_BLOCKED_REASON
    ]

    site.calls = 0
    assert (await ex.extract(_URL)).failure_reason == HOST_BLOCKED_REASON
    assert site.calls == 0

    # 時間が来たら UA を替えず 1 回だけ試し、まだ遮断中なら次の周期まで触らない
    clock.now += PROBE_INTERVAL
    await ex.extract(_URL)
    await ex.extract(_URL)
    assert site.calls == 1


@pytest.mark.asyncio
async def test_successful_probe_reopens_host(tracker: HostBlockTracker, clock: _Clock) -> None:
    site = _Site()
    ex = _extractor(site, tracker)
    await _open(ex)
    site.blocked = False
    clock.now += PROBE_INTERVAL

    assert (await ex.extract(_URL)).success
    assert (await ex.extract(_URL)).success


@pytest.mark.asyncio
async def test_probe_recovers_through_browser(tracker: HostBlockTracker, clock: _Clock) -> None:
    ex = _extractor(_Site(), tracker)
    await _open(ex)
    clock.now += PROBE_INTERVAL
    ok = ExtractionResult(url=_URL, success=True, text="x" * 300)
    ex._extract_with_playwright = AsyncMock(return_value=ok)  # type: ignore[method-assign]

    assert (await ex.extract(_URL)).success
    assert tracker.admit(_URL) == "normal"


@pytest.mark.asyncio
async def test_extractor_without_browser_neither_opens_nor_probes(
    tracker: HostBlockTracker, clock: _Clock
) -> None:
    site = _Site()
    plain = ContentExtractor(
        client=site.client(), enable_playwright_fallback=False, block_tracker=tracker
    )
    assert set(await _open(plain)) == {ACCESS_DENIED_REASON}
    assert tracker.admit(_URL) == "normal"

    await _open(_extractor(_Site(), tracker))
    clock.now += PROBE_INTERVAL
    site.calls = 0
    assert (await plain.extract(_URL)).failure_reason == HOST_BLOCKED_REASON
    assert site.calls == 0
    assert tracker.admit(_URL) == "probe"


@pytest.mark.asyncio
async def test_other_403_keeps_existing_behaviour(tracker: HostBlockTracker) -> None:
    site = _Site(html="blocked")
    ex = _extractor(site, tracker)
    for _ in range(OPEN_AFTER_BLOCKS + 1):
        assert (await ex.extract(_URL)).failure_reason == "http_error_403"
    assert site.calls == 4 * (OPEN_AFTER_BLOCKS + 1)


def test_state_is_shared_between_processes(tmp_path: Path, clock: _Clock) -> None:
    path = tmp_path / "state.json"
    first = HostBlockTracker(path, clock=clock)
    for _ in range(OPEN_AFTER_BLOCKS):
        first.record_block(_URL)

    second = HostBlockTracker(path, clock=clock)
    assert second.admit(_URL) == "skip"
    assert second.admit("https://other.example.com/") == "normal"


def test_success_resets_the_count(tracker: HostBlockTracker) -> None:
    for _ in range(OPEN_AFTER_BLOCKS - 1):
        tracker.record_block(_URL)
    tracker.record_success(_URL)
    tracker.record_block(_URL)
    assert tracker.admit(_URL) == "normal"


@pytest.mark.parametrize("content", ["{broken", "[]", '{"example.com": {"blocks": "x"}}'])
def test_broken_state_file_does_not_stop_fetching(
    tmp_path: Path, clock: _Clock, content: str
) -> None:
    path = tmp_path / "state.json"
    path.write_text(content, encoding="utf-8")
    assert HostBlockTracker(path, clock=clock).admit(_URL) == "normal"


@pytest.mark.asyncio
async def test_playwright_does_not_return_block_page_as_body(tracker: HostBlockTracker) -> None:
    """本番の 33 件はブラウザ取得が 403 の画面の文を「成功」で返して概要への代替を塞いだ。"""
    ex = ContentExtractor(block_tracker=tracker, playwright_post_load_wait_ms=0)
    page = MagicMock(goto=AsyncMock(return_value=MagicMock(status=403)))
    page.content = AsyncMock(return_value=_BLOCK_HTML)
    context = MagicMock(
        add_init_script=AsyncMock(), new_page=AsyncMock(return_value=page), close=AsyncMock()
    )
    ex._playwright_browser = MagicMock(
        new_context=AsyncMock(return_value=context), close=AsyncMock()
    )

    assert await ex._extract_with_playwright(_URL) is None
    await ex.aclose()


_LEAD = (
    "国土交通省は2026年12月25日、同省のメールシステムへの不正アクセスにより、職員のメールの一部が"
    "第三者に閲覧され、個人情報が外部へ漏洩した可能性があると発表しました。12月16日に事案が判明し、"
    "国土交通省は関係機関..."
)
_TITLE = "国土交通省にサイバー攻撃"


def _article(lead: str = _LEAD) -> Article:
    html = f'<p>{lead}</p><p>The post <a href="#">{_TITLE}</a> first appeared on <a>例</a>.</p>'
    return Article(
        id="rss:1",
        title=_TITLE,
        url=_URL,
        summary_html=html,
        published=_NOW,
        feed_title="f",
        feed_url="https://f.example.com",
    )


def _failed(reason: str) -> ExtractionResult:
    return ExtractionResult(url=_URL, success=False, failure_reason=reason)


@pytest.mark.parametrize("denied", [HOST_BLOCKED_REASON, ACCESS_DENIED_REASON])
def test_blocked_article_uses_feed_excerpt(denied: str) -> None:
    body, source, reason = _resolve_body(_article(), _failed(denied))
    assert (body, source, reason) == (_LEAD, "feed_summary", denied)
    assert _degenerate_body_reason(body, title=_TITLE, extraction_reason=reason) is None
    # 遮断以外の失敗には従来の薄い本文の関門を当てる
    assert _degenerate_body_reason(body, title=_TITLE, extraction_reason="timeout") == "thin_body"


def test_blocked_article_without_real_excerpt_is_not_summarized() -> None:
    body, _, reason = _resolve_body(_article(lead="続報です。"), _failed(HOST_BLOCKED_REASON))
    result = _degenerate_body_reason(body, title=_TITLE, extraction_reason=reason)
    assert result is not None and result.startswith("body_too_short")


def test_blocked_articles_stay_in_queue_behind_others(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=str(tmp_path / "q.db"))
    rid = repo.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="t", dry_run=False))
    old = datetime.now(UTC) - timedelta(days=10)
    for aid, reason in (
        ("blocked", HOST_BLOCKED_REASON),
        ("deferred", "dns_error"),
        ("other", "timeout"),
    ):
        repo.add_article(
            ArticleRecord(
                run_id=rid, article_id=aid, title="t", url=f"https://ex.com/{aid}", status="posted"
            )
        )
        repo.update_article_body(aid, "short", source="feed_summary", failure_reason=reason)
    for _ in range(5):
        repo.record_refetch_failure("blocked", reason=HOST_BLOCKED_REASON)

    assert [a for a, _ in repo.list_articles_needing_refetch()] == ["other", "deferred", "blocked"]

    # 遮断が 3 日を超えても対象に残る (他の見送りは従来どおり外れる)
    with repo._connect() as conn:
        conn.execute("UPDATE articles SET created_at=?", (old.isoformat(),))
    assert [a for a, _ in repo.list_articles_needing_refetch()] == ["other", "blocked"]
