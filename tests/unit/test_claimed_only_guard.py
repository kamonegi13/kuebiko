"""Phase 1-05: claimed_only 速報分離ガード単体テスト。"""

from __future__ import annotations

from src.cti.claimed_only_guard import (
    CLAIMED_ONLY_PREFIX,
    enforce_claimed_only_routing,
    is_claimed_only,
    with_claimed_only_prefix,
)


def test_claimed_only_forbidden_on_alert_and_demoted_by_japan_flag() -> None:
    res_jp = enforce_claimed_only_routing(
        channel="alert",
        title="LockBit: Example Corp (JP)",
        confirmation="claimed_only",
        is_japan=True,
    )
    assert res_jp.demoted is True
    assert res_jp.channel == "japan_watch"
    assert res_jp.title.startswith(CLAIMED_ONLY_PREFIX)
    assert res_jp.reason == "claimed_only_alert_forbidden"

    # H2: 非日本案件は japan_watch を汚染せず watch へ降格する
    res_non_jp = enforce_claimed_only_routing(
        channel="alert",
        title="LockBit: Foreign Corp (US)",
        confirmation="claimed_only",
        is_japan=False,
    )
    assert res_non_jp.demoted is True
    assert res_non_jp.channel == "watch"
    assert res_non_jp.title.startswith(CLAIMED_ONLY_PREFIX)


def test_ransomware_live_feed_treated_as_claimed_only() -> None:
    assert is_claimed_only(confirmation="", feed_title="ransomware.live") is True
    res = enforce_claimed_only_routing(
        channel="alert",
        title="Akira: Sample K.K. (JP)",
        confirmation="",
        is_japan=True,
        feed_title="ransomware.live",
    )
    assert res.channel == "japan_watch"
    assert res.title == f"{CLAIMED_ONLY_PREFIX} Akira: Sample K.K. (JP)"


def test_confirmed_article_passes_to_alert_without_prefix() -> None:
    res = enforce_claimed_only_routing(
        channel="alert",
        title="A 社でシステム停止を確認",
        confirmation="confirmed",
        is_japan=True,
        feed_title="ITmedia",
    )
    assert res.demoted is False
    assert res.channel == "alert"
    assert res.title == "A 社でシステム停止を確認"


def test_prefix_is_idempotent() -> None:
    once = with_claimed_only_prefix("Test Title")
    twice = with_claimed_only_prefix(once)
    assert once == twice == f"{CLAIMED_ONLY_PREFIX} Test Title"
