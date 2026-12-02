"""Grok の取得が 11-30 から全件「本文が描かれない」で落ちた件の修正 (2026-12-03)。

原因: grok.com の画面の作り替えで、応答は ``[data-testid='assistant-message']`` の中の
streamdown の段落 (``<p>``) に描かれるようになり、従来の selector
(``[class*='markdown']`` / ``.prose`` / ``main``) が 1 つも当たらなくなった。
ログイン・Cloudflare の問題ではない (状態 200・会話の題と本文は画面に出ている)。

あわせて、通知メールのアイコン画像 (``/icon-192x192.png``) と自動化の管理画面
(``/automations?automationId=…``) もレポートとして開き、それぞれ本文の描画を 30 秒
待っていた (1 通あたり ~70 秒の空費)。本文が描かれない回は 1 通 ~107 秒 × 11 通で
段の上限 20 分に当たり、理由のないまま kill されていた。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.grok.fetcher import (
    BODY_RENDER_POLL_MS,
    DEFAULT_BODY_SELECTORS,
    GrokFetcher,
    GrokFetchResult,
)
from src.pipeline.grok_source_errors import grok_source_errors
from src.tools.imap_client import EmailMessage
from src.tools.source_router import (
    GROK_UNRENDERED_ABORT_STREAK,
    GrokEmailSource,
)

CHAT = "https://grok.com/chat/11111111-2222-3333-4444-555555555555"
ICON = "https://grok.com/icon-192x192.png"
AUTOMATION = "https://grok.com/automations?automationId=aaaa"
UNSUBSCRIBE = "https://grok.com/http/task-unsubscribe?task=t"


def _email(uid: str, urls: list[str]) -> EmailMessage:
    return EmailMessage(
        uid=uid,
        subject="Grok task",
        sender="noreply@x.ai",
        received_at=datetime(2026, 12, 2, tzinfo=UTC),
        body_text="",
        body_html="<a href='x'>Continue reading</a>",
        extracted_urls=urls,
    )


def _notification(uid: str, chat: str = CHAT) -> EmailMessage:
    """12 月の通知メールと同じ並び (アイコン → 本文 → 管理画面 → 解除)。"""
    return _email(uid, [ICON, chat, AUTOMATION, UNSUBSCRIBE])


def _rendered(url: str) -> GrokFetchResult:
    return GrokFetchResult(
        url=url,
        final_url=url.replace("/chat/", "/c/"),
        html="<html></html>",
        body_text='{"tweet_id":"1","url":"https://x.com/a/status/1"}',
        title="Grok",
        success=True,
    )


def _unrendered(url: str) -> GrokFetchResult:
    return GrokFetchResult(
        url=url,
        final_url=url.replace("/chat/", "/c/"),
        html="<html><body>Grok</body></html>",
        body_text="",
        title="Grok",
        success=True,
    )


# ---------- fetcher: DOM ----------


def test_new_assistant_message_selector_is_tried_first() -> None:
    """新しい画面の応答の入れ物 (題・思考の折り畳みを除く) を最初に試す。"""
    assert DEFAULT_BODY_SELECTORS[0] == "[data-testid='assistant-message'] > div:not([data-testid])"
    # 旧画面の selector も後ろに残す (戻ったときに読める)
    assert "[class*='markdown']" in DEFAULT_BODY_SELECTORS


def _fetcher_with_page(tmp_path: Path, page_url: str) -> tuple[GrokFetcher, MagicMock]:
    page = MagicMock()
    page.goto = AsyncMock(return_value=MagicMock(status=200))
    page.wait_for_timeout = AsyncMock()
    page.content = AsyncMock(return_value="<html></html>")
    page.title = AsyncMock(return_value="x")
    page.url = page_url
    ctx = MagicMock()
    ctx.set_default_navigation_timeout = MagicMock()
    ctx.add_init_script = AsyncMock()
    ctx.new_page = AsyncMock(return_value=page)
    ctx.close = AsyncMock()
    browser = MagicMock()
    browser.new_context = AsyncMock(return_value=ctx)
    fetcher = GrokFetcher(state_path=tmp_path / "state.json")
    fetcher._browser = browser

    async def _empty(_page: object) -> str:
        return ""

    fetcher._extract_body_text = _empty  # type: ignore[method-assign,assignment]  # テストの差し替え
    return fetcher, page


@pytest.mark.asyncio
async def test_non_report_page_is_not_polled_for_a_body(tmp_path: Path) -> None:
    """レポートでない URL (画像・管理画面) は本文の描画を待たない (30 秒の空費をしない)。"""
    fetcher, page = _fetcher_with_page(tmp_path, ICON)

    result = await fetcher.fetch(ICON)

    assert result.body_text == ""
    polls = [c for c in page.wait_for_timeout.await_args_list if c.args == (BODY_RENDER_POLL_MS,)]
    assert polls == []


@pytest.mark.asyncio
async def test_report_page_is_still_polled(tmp_path: Path) -> None:
    fetcher, page = _fetcher_with_page(tmp_path, CHAT)

    await fetcher.fetch(CHAT)

    polls = [c for c in page.wait_for_timeout.await_args_list if c.args == (BODY_RENDER_POLL_MS,)]
    assert polls


# ---------- source: どのリンクを開くか ----------


@pytest.mark.asyncio
async def test_only_report_links_are_fetched_from_a_notification() -> None:
    imap = AsyncMock()
    imap.fetch_unread.return_value = [_notification("1")]
    grok = AsyncMock()
    grok.fetch.side_effect = _rendered

    source = GrokEmailSource(imap, grok, MagicMock(), mark_as_read=True)
    articles = await source.fetch(max_count=5)

    assert [c.args[0] for c in grok.fetch.await_args_list] == [CHAT]
    assert len(articles) == 1
    # アイコン・管理画面を開かないので、メールは読み切れた扱い (既読の候補)
    assert await source.commit_seen() == imap.mark_seen.return_value


@pytest.mark.asyncio
async def test_share_links_are_still_followed() -> None:
    share = "https://grok.com/share/abc"
    imap = AsyncMock()
    imap.fetch_unread.return_value = [_email("1", [ICON, share])]
    grok = AsyncMock()
    grok.fetch.side_effect = _rendered

    await GrokEmailSource(imap, grok, MagicMock()).fetch(max_count=5)

    assert [c.args[0] for c in grok.fetch.await_args_list] == [share]


# ---------- source: 描画失敗が続いたら打ち切る ----------


@pytest.mark.asyncio
async def test_consecutive_unrendered_reports_abort_the_run() -> None:
    emails = [_notification(str(i), f"{CHAT[:-1]}{i}") for i in range(6)]
    imap = AsyncMock()
    imap.fetch_unread.return_value = emails
    grok = AsyncMock()
    grok.fetch.side_effect = _unrendered

    source = GrokEmailSource(imap, grok, MagicMock(), mark_as_read=True)
    articles = await source.fetch(max_count=15)

    assert articles == []
    assert grok.fetch.await_count == GROK_UNRENDERED_ABORT_STREAK
    assert source.last_aborted_count == len(emails) - GROK_UNRENDERED_ABORT_STREAK
    # 打ち切ったメールは未読のまま (次の回で取り直す)
    assert await source.commit_seen() == 0
    imap.mark_seen.assert_not_called()


@pytest.mark.asyncio
async def test_unrendered_after_a_success_does_not_abort() -> None:
    """1 件でも読めた回は画面の問題ではない (個別の遅い会話) ので打ち切らない。"""
    emails = [_notification(str(i), f"{CHAT[:-1]}{i}") for i in range(5)]
    imap = AsyncMock()
    imap.fetch_unread.return_value = emails
    grok = AsyncMock()

    async def _fetch(url: str) -> GrokFetchResult:
        return _rendered(url) if url.endswith("0") else _unrendered(url)

    grok.fetch.side_effect = _fetch

    source = GrokEmailSource(imap, grok, MagicMock())
    articles = await source.fetch(max_count=15)

    assert len(articles) == 1
    assert grok.fetch.await_count == len(emails)
    assert source.last_aborted_count == 0


@pytest.mark.asyncio
async def test_aborted_counter_resets_each_run() -> None:
    imap = AsyncMock()
    imap.fetch_unread.return_value = [_notification(str(i)) for i in range(4)]
    grok = AsyncMock()
    grok.fetch.side_effect = _unrendered
    source = GrokEmailSource(imap, grok, MagicMock())
    await source.fetch(max_count=15)
    assert source.last_aborted_count > 0

    imap.fetch_unread.return_value = []
    await source.fetch(max_count=15)

    assert source.last_aborted_count == 0


# ---------- source: 1 回の取得の時間の上限 ----------


@pytest.mark.asyncio
async def test_fetch_budget_carries_over_remaining_emails() -> None:
    """取得の時間の上限を過ぎたら、残りのメールは開かず次の回へ繰り越す (未読のまま)。"""
    ticks = iter([0.0, 0.0, 10_000.0])
    emails = [_notification(str(i), f"{CHAT[:-1]}{i}") for i in range(3)]
    imap = AsyncMock()
    imap.fetch_unread.return_value = emails
    grok = AsyncMock()
    grok.fetch.side_effect = _rendered

    source = GrokEmailSource(imap, grok, MagicMock(), clock=lambda: next(ticks))
    articles = await source.fetch(max_count=15)

    assert len(articles) == 1
    assert grok.fetch.await_count == 1
    assert source.last_budget_skipped_count == 2


# ---------- run の errors に理由を載せる ----------


def test_abort_reason_reaches_run_errors() -> None:
    source = MagicMock(spec=GrokEmailSource)
    source.last_session_expired_count = 0
    source.last_blocked_count = 0
    source.last_not_rendered_count = 2
    source.last_unrendered_summary_count = 0
    source.last_expiring_count = 0
    source.last_aborted_count = 7
    source.last_budget_skipped_count = 0

    errors = grok_source_errors(source)

    assert any("2 件のレポートの本文が画面に描かれなかった" in e for e in errors)
    assert any("7 通" in e and "打ち切" in e for e in errors)


def test_budget_carry_over_is_an_error_only_when_nothing_was_read() -> None:
    source = MagicMock(spec=GrokEmailSource)
    for name in (
        "last_session_expired_count",
        "last_blocked_count",
        "last_not_rendered_count",
        "last_unrendered_summary_count",
        "last_expiring_count",
        "last_aborted_count",
    ):
        setattr(source, name, 0)
    source.last_budget_skipped_count = 3

    assert any("3 通" in e for e in grok_source_errors(source, fetched_articles=0))
    assert grok_source_errors(source, fetched_articles=4) == []


def test_non_grok_source_has_no_errors() -> None:
    assert grok_source_errors(object()) == []
