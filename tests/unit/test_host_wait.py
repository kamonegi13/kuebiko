"""サイト側の障害が続く間、記事の再取得回数を使わずに待つ (HOST_WAIT、2026-12-26)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog

from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository
from src.tools.content_extractor import ContentExtractor
from src.tools.host_wait import (
    HOST_WAIT_REASON,
    MAX_INTERVAL,
    OPEN_AFTER_FAILURES,
    PROBE_INTERVAL,
    HostWaitTracker,
    is_site_failure,
)

_HTML = (
    "<html><body><article>" + "<p>Officials confirmed the breach.</p>" * 30 + "</article></body>"
)


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 26, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class _Site:
    def __init__(self) -> None:
        self.status = 520
        self.calls = 0

    def extractor(self, waits: HostWaitTracker) -> ContentExtractor:
        def handler(_request: httpx.Request) -> httpx.Response:
            self.calls += 1
            return httpx.Response(self.status, text=_HTML if self.status == 200 else "error")

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return ContentExtractor(client=client, wait_tracker=waits)


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def waits(tmp_path: Path, clock: _Clock) -> HostWaitTracker:
    return HostWaitTracker(tmp_path / "wait.json", clock=clock)


def _url(i: int) -> str:
    return f"https://example.com/{i}"


def _fail(waits: HostWaitTracker, n: int = OPEN_AFTER_FAILURES) -> None:
    for i in range(n):
        waits.record_failure(_url(i))


@pytest.mark.parametrize(
    ("reason", "browser_tried", "expected"),
    [
        ("http_error_520", False, True),
        ("http_error_403", True, True),
        ("http_error_403", False, False),  # ブラウザの上限に達しただけかもしれない
        ("js_challenge", True, True),
        ("js_challenge", False, False),
        ("http_error_404", True, False),
        ("timeout", False, False),  # こちらの回線の問題かもしれない
        ("content_too_short", True, False),
        ("host_blocked", True, False),
        (None, True, False),
    ],
)
def test_site_failure_reasons(reason: str | None, browser_tried: bool, expected: bool) -> None:
    assert is_site_failure(reason, browser_tried=browser_tried) is expected


def test_waits_after_failures_on_different_articles(waits: HostWaitTracker) -> None:
    _fail(waits, OPEN_AFTER_FAILURES - 1)
    assert waits.admit(_url(99)) == "normal"
    waits.record_failure(_url(98))
    assert waits.admit(_url(99)) == "skip"
    assert waits.admit("https://other.example.com/1") == "normal"


def test_one_broken_article_does_not_put_the_site_on_hold(waits: HostWaitTracker) -> None:
    for _ in range(OPEN_AFTER_FAILURES * 2):
        waits.record_failure(_url(1))
    assert waits.admit(_url(2)) == "normal"


def test_success_resets_the_count(waits: HostWaitTracker) -> None:
    _fail(waits, OPEN_AFTER_FAILURES - 1)
    waits.record_success(_url(50))
    waits.record_failure(_url(51))
    assert waits.admit(_url(52)) == "normal"
    assert waits.recovered_hosts() == ()


def test_probe_interval_doubles_up_to_the_cap(waits: HostWaitTracker, clock: _Clock) -> None:
    _fail(waits)
    interval = PROBE_INTERVAL
    for i in range(6):
        clock.now += interval - timedelta(seconds=1)
        assert waits.admit(_url(i)) == "skip"
        clock.now += timedelta(seconds=1)
        assert waits.admit(_url(i), can_probe=False) == "skip"
        assert waits.admit(_url(i)) == "probe"
        assert waits.admit(_url(i)) == "skip"  # 確認は 1 記事だけ
        waits.record_failure(_url(i), probing=True)
        interval = min(interval * 2, MAX_INTERVAL)
    assert interval == MAX_INTERVAL


def test_failures_already_in_flight_do_not_lengthen_the_interval(
    waits: HostWaitTracker, clock: _Clock
) -> None:
    """並列に取得中だった記事の失敗は、待機に入った後に届いても確認間隔を延ばさない。"""
    _fail(waits, OPEN_AFTER_FAILURES + 3)
    clock.now += PROBE_INTERVAL
    assert waits.admit(_url(99)) == "probe"


def test_recovery_is_reported_until_cleared(waits: HostWaitTracker, clock: _Clock) -> None:
    _fail(waits)
    clock.now += PROBE_INTERVAL
    assert waits.admit(_url(1)) == "probe"
    waits.record_success(_url(1))
    assert waits.admit(_url(2)) == "normal"
    assert waits.recovered_hosts() == ("example.com",)
    waits.clear_recovered(("example.com",))
    assert waits.recovered_hosts() == ()


@pytest.mark.parametrize("content", ["{broken", "[]", '{"hosts": {"a": {"failures": "x"}}}'])
def test_broken_state_does_not_stop_fetching(tmp_path: Path, content: str) -> None:
    path = tmp_path / "wait.json"
    path.write_text(content, encoding="utf-8")
    assert HostWaitTracker(path).admit(_url(1)) == "normal"


async def _extract(ex: ContentExtractor, n: int, start: int = 0) -> list[str | None]:
    return [(await ex.extract(_url(i))).failure_reason for i in range(start, start + n)]


@pytest.mark.asyncio
async def test_on_stops_contacting_and_recovers(
    waits: HostWaitTracker, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOST_WAIT", "1")
    site = _Site()
    ex = site.extractor(waits)
    reasons = await _extract(ex, OPEN_AFTER_FAILURES)
    assert reasons == ["http_error_520"] * (OPEN_AFTER_FAILURES - 1) + [HOST_WAIT_REASON]

    site.calls = 0
    assert await _extract(ex, 3, start=50) == [HOST_WAIT_REASON] * 3
    assert site.calls == 0

    site.status = 200
    clock.now += PROBE_INTERVAL
    assert await _extract(ex, 2, start=60) == [None, None]
    assert waits.recovered_hosts() == ("example.com",)


@pytest.mark.asyncio
async def test_shadow_only_records_what_it_would_do(
    waits: HostWaitTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """shadow は取得を変えず、待っていたら取り逃した記事 (skip なのに成功) を記録に残す。"""
    monkeypatch.setenv("HOST_WAIT", "shadow")
    site = _Site()
    ex = site.extractor(waits)
    with structlog.testing.capture_logs() as logs:
        assert set(await _extract(ex, OPEN_AFTER_FAILURES)) == {"http_error_520"}
        site.status = 200
        assert await _extract(ex, 1, start=50) == [None]
    events: list[tuple[Any, Any]] = [
        (e["decision"], e["outcome"]) for e in logs if e["event"] == "host_wait"
    ]
    assert events == [("opened", "failure"), ("skip", "success")]
    # 実際に有効なら取りに行かなかった記事なので、その成功で待機を解かない
    assert waits.admit(_url(51)) == "skip"


@pytest.mark.asyncio
async def test_off_keeps_no_state(waits: HostWaitTracker, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOST_WAIT", "0")
    site = _Site()
    await _extract(site.extractor(waits), OPEN_AFTER_FAILURES + 2)
    assert site.calls == OPEN_AFTER_FAILURES + 2
    assert waits.admit(_url(99)) == "normal"


# ---- 再取得の待ち行列 ----


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "q.db")


def _add(
    repo: RunHistoryRepository,
    aid: str,
    reason: str,
    *,
    attempts: int = 0,
    age: timedelta = timedelta(0),
    host: str = "example.com",
) -> None:
    rid = repo.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="t", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=rid, article_id=aid, title="t", url=f"https://{host}/{aid}", status="posted"
        )
    )
    repo.update_article_body(aid, "short", source="feed_summary", failure_reason=reason)
    with repo._connect() as conn:
        conn.execute(
            "UPDATE articles SET refetch_attempts=?, created_at=? WHERE article_id=?",
            (attempts, (datetime.now(UTC) - age).isoformat(), aid),
        )


def _queue(repo: RunHistoryRepository) -> set[str]:
    return {aid for aid, _ in repo.list_articles_needing_refetch()}


def test_retries_are_spaced_out(repo: RunHistoryRepository) -> None:
    hours = timedelta(hours=1)
    _add(repo, "first", "http_error_500")
    _add(repo, "second-early", "http_error_500", attempts=1, age=5 * hours)
    _add(repo, "second", "http_error_500", attempts=1, age=7 * hours)
    _add(repo, "third-early", "http_error_500", attempts=2, age=23 * hours)
    _add(repo, "third", "http_error_500", attempts=2, age=25 * hours)
    _add(repo, "exhausted", "http_error_500", attempts=3, age=90 * hours)
    assert _queue(repo) == {"first", "second", "third"}


def test_thin_page_is_refetched_only_once(repo: RunHistoryRepository) -> None:
    _add(repo, "thin", "refetched_degenerate:thin_body", attempts=1, age=timedelta(days=2))
    assert _queue(repo) == set()


def test_waiting_articles_keep_their_attempts(repo: RunHistoryRepository) -> None:
    _add(repo, "waiting", "http_error_520", age=timedelta(days=10))
    for _ in range(5):
        repo.record_refetch_failure("waiting", reason=HOST_WAIT_REASON)
    assert _queue(repo) == {"waiting"}


def test_recovered_site_gets_its_recent_articles_back(repo: RunHistoryRepository) -> None:
    day = timedelta(days=1)
    _add(repo, "exhausted", "http_error_520", attempts=3, age=10 * day)
    _add(repo, "challenge", "js_challenge", attempts=3, age=10 * day)
    _add(repo, "old", "http_error_520", attempts=3, age=40 * day)
    _add(repo, "gone", "http_error_404", attempts=3, age=10 * day)
    _add(repo, "duplicate", "http_error_520", attempts=3, age=10 * day)
    _add(repo, "elsewhere", "http_error_520", attempts=3, age=10 * day, host="other.com")
    with repo._connect() as conn:
        conn.execute("UPDATE articles SET duplicate_of='x' WHERE article_id='duplicate'")

    assert repo.reset_refetch_attempts("example.com") == 2
    assert _queue(repo) == {"exhausted", "challenge"}


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "expected"), [("1", 0), ("shadow", 3)])
async def test_backlog_job_releases_recovered_sites_only_when_on(
    repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch, mode: str, expected: int
) -> None:
    from src.ui.services import body_refetch_backlog as job

    monkeypatch.setenv("HOST_WAIT", mode)
    _add(repo, "a", "http_error_520", attempts=3, age=timedelta(days=5))
    waits = HostWaitTracker()
    _fail(waits)
    waits.record_success(_url(1))

    job.release_recovered_sites(repo)

    with repo._connect() as conn:
        row = conn.execute("SELECT refetch_attempts AS n FROM articles").fetchone()
    assert row["n"] == expected
    assert (waits.recovered_hosts() == ()) is (mode == "1")
