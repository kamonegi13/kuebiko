"""adversary_official 区分 (config 一致) と共通注意書き定数のテスト。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from src.cti import adversary_claims as ac
from src.cti.source_basis import (
    classify_source_tier,
    invalidate_reliability_cache,
)
from src.grok.link_fetch import _SECTION_HEADER
from src.tools.untrusted_text import UNTRUSTED_TEXT_NOTICE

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


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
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


def test_grok_link_header_still_carries_the_same_notice() -> None:
    # 文言を共通化しても Grok 参照先の節の中身は変わらない
    assert UNTRUSTED_TEXT_NOTICE in _SECTION_HEADER
    assert "投稿の内容が主で、参照先は補足。" in _SECTION_HEADER
