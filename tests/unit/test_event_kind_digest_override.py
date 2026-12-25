"""日報・ニュースレターの形の記事の種別を roundup に上書きする (2026-11-22)。"""

from __future__ import annotations

from datetime import UTC, datetime

from src.eventnews.models import MemberArticle
from src.ui.services import eventnews_hourly_job as job


def _member(body: str, title: str = "The World's Biggest Crypto Heist") -> MemberArticle:
    return MemberArticle(
        article_id="a1",
        title=title,
        url="https://news.example/2026/10/30/heist/",
        feed_title="F",
        feed_url="https://news.example/feed",
        host="news.example",
        importance="medium",
        category="apt",
        status="posted",
        anchor_ts=datetime(2026, 10, 30, tzinfo=UTC),
        summary="s",
        body=body,
        entities=frozenset(),
    )


_DIGEST = "Welcome back to World Brief, where we're looking at a heist, an election and NATO."


def test_overrides_digest_to_roundup() -> None:
    got = job._digest_override(_member(_DIGEST), "breach", "m")
    assert got == ("roundup", job.DIGEST_OVERRIDE_MODEL)


def test_non_digest_is_untouched() -> None:
    plain = _member("Hackers stole $6 billion from the exchange on Thursday.")
    assert job._digest_override(plain, "breach", "m") == ("breach", "m")
