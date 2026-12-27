"""eventnews runner の版保存 (`source_ids`, CT-16) のテスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.eventnews import generator, runner
from src.eventnews.models import EventNewsDraft, FactItem, ItemState, MemberArticle
from src.storage.run_history import RunHistoryRepository


def _member(aid: str, *, feed_title: str, feed_url: str, ts: datetime) -> MemberArticle:
    return MemberArticle(
        article_id=aid,
        url=f"https://kuebiko.example/{aid}",
        title=f"Title {aid}",
        feed_title=feed_title,
        feed_url=feed_url,
        host="kuebiko.example",
        importance="high",
        category="vuln",
        status="posted",
        anchor_ts=ts,
        summary=f"Summary text for {aid} about CVE-2026-9999 vulnerability.",
        body=f"Detailed body text for {aid} describing CVE-2026-9999 impact and mitigation.",
        entities=frozenset({("cve", "CVE-2026-9999")}),
    )


@pytest.mark.asyncio
async def test_version_stores_source_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_generate_version が select_members の順で source_ids を版に保存する。"""
    repo = RunHistoryRepository(db_path=tmp_path / "test.db")
    t1 = datetime(2026, 12, 27, 1, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 27, 2, 0, tzinfo=UTC)
    repo.create_event_item(
        item_id="ev-ct16",
        origin="live",
        first_reported_at=t1,
        last_reported_at=t2,
        importance="high",
        independent_sources=2,
    )
    # 参加順は news (a1) が先、official (a2) が後 → select_members は official (a2) を先にする
    m_news = _member(
        "a1",
        feed_title="BleepingComputer",
        feed_url="https://www.bleepingcomputer.com/feed/",
        ts=t1,
    )
    m_official = _member(
        "a2",
        feed_title="CISA Alerts",
        feed_url="https://www.cisa.gov/cybersecurity-advisories/all.xml",
        ts=t2,
    )
    repo.add_event_member(
        item_id="ev-ct16",
        article_id="a1",
        joined_at=t1,
        contributed_new_facts=True,
        join_signal="seed",
    )
    repo.add_event_member(
        item_id="ev-ct16",
        article_id="a2",
        joined_at=t2,
        contributed_new_facts=True,
        join_signal="cve",
    )

    state = ItemState(
        item_id="ev-ct16",
        first_reported_at=t1,
        last_reported_at=t2,
        status="new",
        importance="high",
        current_version=0,
        member_ids=("a1", "a2"),
    )
    live_item = runner._LiveItem(snapshot=state, members=[m_news, m_official])

    draft = EventNewsDraft(
        headline="CVE-2026-9999 の注意喚起",
        bluf="CVE-2026-9999 が公表された。",
        key_points=["注意喚起が公開された"],
        facts=[
            FactItem(
                text="公的機関が注意喚起を公開した。",
                source_index=1,
                paragraph=1,
                section="what",
            ),
            FactItem(
                text="続報で詳細が報じられた。",
                source_index=2,
                paragraph=1,
                section="context",
            ),
        ],
        discrepancies=[],
        caveats=[],
        unknowns=[],
    )

    async def _fake_generate(
        selected: Any, allowed: str, llm: Any, *, rewrite_hint: str = ""
    ) -> EventNewsDraft:
        return draft

    monkeypatch.setattr(generator, "generate_draft", _fake_generate)
    monkeypatch.setattr(runner, "eventnews_split_discrepancy_on", lambda: False)
    monkeypatch.setattr(runner, "_rewrite_hints", lambda *a, **kw: [])

    fake_llm: Any = SimpleNamespace(model="test-model")
    gate, _ = await runner._generate_version(
        repo,
        live_item,
        fake_llm,
        t2,
        "[]",
        bump_current_version_at=t2,
    )
    assert gate is not None

    versions = repo.list_event_versions("ev-ct16")
    assert len(versions) == 1
    assert versions[0].source_ids == ("a2", "a1")
