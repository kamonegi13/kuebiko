"""事象ニュース行の受け渡し (IN-07 手順1〜3) の単体テスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from src.eventnews.handover import (
    event_status,
    handover_facts,
    parse_handover_rows,
    serialize_handover_rows,
)
from src.eventnews.models import MemberArticle
from src.eventnews.v8_rows import EventNewsDraftV9Slim, FactRowV8
from src.storage.run_history import RunHistoryRepository


def _member(aid: str = "a1") -> MemberArticle:
    return MemberArticle(
        article_id=aid,
        title="Report",
        summary="Summary",
        body="Body",
        url="https://example.com/1",
        feed_title="CISA",
        feed_url="https://www.cisa.gov/feed",
        host="www.cisa.gov",
        anchor_ts=datetime(2026, 12, 28, 0, 0, tzinfo=UTC),
        importance="high",
        category="breach",
        status="posted",
        entities=frozenset(),
    )


def _slim_draft(*rows: FactRowV8) -> EventNewsDraftV9Slim:
    return EventNewsDraftV9Slim(
        headline="見出し",
        bluf="要約",
        key_points=["要点"],
        facts=list(rows),
        caveats=[],
        unknowns=[],
    )


def test_probe_is_attempted() -> None:
    """試行・偵察・probing の表現は attempted に分類される。"""
    assert (
        event_status("Attackers probed the gateway.", "ゲートウェイへの探索が行われた。")
        == "attempted"
    )
    assert event_status("侵入を試みた形跡がある。", "不正アクセスを試みた。") == "attempted"


def test_claim_wins_over_confirmed() -> None:
    """claimed は confirmed より優先される (犯行声明と公表が共存しても claimed)。"""
    assert (
        event_status(
            "Group claimed responsibility and company disclosed notice.",
            "攻撃者が犯行声明を出し、同社が公表した。",
        )
        == "claimed"
    )
    assert event_status("Victim confirmed the breach.", "被害を確認した。") == "confirmed"
    assert event_status("調査した。", "当局が調査した。") == "unstated"


def test_date_role_survives() -> None:
    """date / date_role / subject / source_tier が HandoverFact と rows_json に保持される。"""
    row = FactRowV8(
        text="攻撃者が 2026-12-20 に侵入を主張した。",
        source_index=1,
        paragraph=1,
        section="what",
        anchor="Actor claimed intrusion on Dec 20.",
        subject="Acme Corp",
        date="2026-12-20",
        date_role="event",
    )
    facts = handover_facts(_slim_draft(row), [_member("art-1")])
    assert len(facts) == 1
    assert facts[0].article_id == "art-1"
    assert facts[0].subject == "Acme Corp"
    assert facts[0].date == "2026-12-20"
    assert facts[0].date_role == "event"
    assert facts[0].status == "claimed"

    parsed = parse_handover_rows(serialize_handover_rows(facts))
    assert parsed[0]["date"] == "2026-12-20"
    assert parsed[0]["date_role"] == "event"
    assert parsed[0]["status"] == "claimed"


def test_rows_json_has_no_anchor() -> None:
    """rows_json には anchor を保存しない (IN-07 手順3)。"""
    row = FactRowV8(
        text="同社は侵害を確認した。",
        source_index=1,
        paragraph=1,
        section="what",
        anchor="Company confirmed unauthorized access to systems.",
        subject="Acme",
        date="2026-12-21",
        date_role="report",
    )
    raw = serialize_handover_rows(handover_facts(_slim_draft(row), [_member()]))
    data = json.loads(raw)
    assert len(data) == 1
    assert "anchor" not in data[0]
    assert "unauthorized access" not in raw


def test_old_version_without_rows_is_accepted(tmp_path: Path) -> None:
    """rows_json が NULL の旧版でも問題なく読み出せる。"""
    repo = RunHistoryRepository(db_path=tmp_path / "ev.db")
    now = datetime(2026, 12, 28, 1, 0, tzinfo=UTC)
    repo.record_event_version(
        item_id="ev-old",
        version=1,
        generated_at=now,
        model="m",
        prompt_version="eventnews-v8",
        headline="旧版",
        body_json='{"bluf":"b","facts":[]}',
        new_facts_json="{}",
        verified_at=now,
        dropped_lines=0,
        repaired_ids=0,
    )
    versions = repo.list_event_versions("ev-old")
    assert len(versions) == 1
    assert versions[0].rows_json is None
    assert parse_handover_rows(versions[0].rows_json) == []
