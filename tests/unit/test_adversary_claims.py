"""adversary_official 区分 (config 一致)・本文の枠 (untrusted framing) のテスト。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from src.cti import adversary_claims as ac
from src.cti.source_basis import (
    classify_source_tier,
    invalidate_reliability_cache,
)
from src.grok.link_fetch import _SECTION_HEADER
from src.pipeline.briefing import _frame_untrusted_body
from src.tools.article_model import Article
from src.tools.untrusted_text import UNTRUSTED_TEXT_NOTICE, wrap_adversary_body

# 実在の機関名を公開リポに書かないため、分類はローカル層 (config/local/) の placeholder で試す
_LOCAL_RELIABILITY = """
adversary_official:
  hosts: [ministry.kuebiko.example]
state_media:
  hosts: [state.kuebiko.example]
research:
  hosts: [vendor.kuebiko.example]
"""
MFA = "https://www.ministry.kuebiko.example/eng/rss.xml"
# 独立系ニュース想定 (.ru ccTLD だが source_tier は news — 信頼性の枠は付けない)
GENERIC_RU_FEED = "https://news.example.ru/rss"
STATE_MEDIA_FEED = "https://www.state.kuebiko.example/rss"
VENDOR_FEED = "https://vendor.kuebiko.example/feed/"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.delenv(ac.PROMPT_FRAMING_ENV, raising=False)
    monkeypatch.setenv("KUEBIKO_LOCAL_CONFIG_DIR", str(tmp_path))
    (tmp_path / "source_reliability.yaml").write_text(_LOCAL_RELIABILITY, encoding="utf-8")
    invalidate_reliability_cache()
    yield
    invalidate_reliability_cache()


class TestTier:
    def test_config_match_detected_without_changing_effective_tier(self) -> None:
        assert classify_source_tier("MFA", MFA) == "news"
        assert ac.is_adversary_official("MFA", MFA)

    def test_state_media_and_vendors_keep_their_existing_tiers(self) -> None:
        assert classify_source_tier("State", "https://www.state.kuebiko.example/rss") == (
            "state_media"
        )
        assert classify_source_tier("Vendor", "https://vendor.kuebiko.example/feed/") == "research"

    def test_ordinary_official_is_unchanged(self) -> None:
        assert classify_source_tier("CISA", "https://www.cisa.gov/feed") == "official"


class TestFraming:
    def test_needed_for_adversary_official_and_state_media_only(self) -> None:
        assert ac.needs_untrusted_framing("MFA", MFA)
        assert ac.needs_untrusted_framing("State", STATE_MEDIA_FEED)
        assert not ac.needs_untrusted_framing("News", GENERIC_RU_FEED, "https://news.example.ru/a")
        assert not ac.needs_untrusted_framing("Vendor", VENDOR_FEED)
        assert not ac.needs_untrusted_framing("CISA", "https://www.cisa.gov/feed", "")

    def test_wrapper_reuses_the_shared_instruction_notice(self) -> None:
        wrapped = wrap_adversary_body("本文")
        assert UNTRUSTED_TEXT_NOTICE in wrapped
        assert wrapped.endswith("本文")
        assert wrap_adversary_body("") == ""

    def test_grok_link_header_still_carries_the_same_notice(self) -> None:
        # 文言を共通化しても Grok 参照先の節の中身は変わらない
        assert UNTRUSTED_TEXT_NOTICE in _SECTION_HEADER
        assert "投稿の内容が主で、参照先は補足。" in _SECTION_HEADER


class TestBriefingFraming:
    def _article(self, feed_url: str, url: str) -> Article:
        return cast(
            Article,
            SimpleNamespace(feed_title="t", feed_url=feed_url, url=url),
        )

    def test_shadow_leaves_body_unchanged(self) -> None:
        art = self._article(STATE_MEDIA_FEED, "https://www.state.kuebiko.example/a")
        assert _frame_untrusted_body(art, "BODY") == "BODY"

    def test_on_wraps_state_media_only_not_generic_ru_or_research(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(ac.PROMPT_FRAMING_ENV, "1")
        state = self._article(STATE_MEDIA_FEED, "https://www.state.kuebiko.example/a")
        ru_news = self._article(GENERIC_RU_FEED, "https://news.example.ru/a")
        vendor = self._article(VENDOR_FEED, "https://vendor.kuebiko.example/a")
        ordinary = self._article("https://www.cisa.gov/feed", "https://www.cisa.gov/a")
        assert UNTRUSTED_TEXT_NOTICE in _frame_untrusted_body(state, "BODY")
        assert _frame_untrusted_body(ru_news, "BODY") == "BODY"
        assert _frame_untrusted_body(vendor, "BODY") == "BODY"
        assert _frame_untrusted_body(ordinary, "BODY") == "BODY"
