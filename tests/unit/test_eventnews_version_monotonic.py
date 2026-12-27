"""事象版の単調採番・現行版優先読み出し・剪定保護の回帰テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.eventnews import generator as gen
from src.eventnews import identifier_gate, quantities, runner
from src.eventnews.models import (
    VERSION_CAP,
    EventNewsDraft,
    FactItem,
    GateResult,
    ItemState,
    MemberArticle,
)
from src.storage.run_history import RunHistoryRepository, RunRecord

_T0 = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
_T1 = _T0 + timedelta(days=11)


def _repo(tmp_path: Path) -> RunHistoryRepository:
    r = RunHistoryRepository(db_path=tmp_path / "ev.db")
    r.start_run(RunRecord(started_at=_T0, pipeline="p", dry_run=False, triggered_by="manual"))
    return r


def _member(aid: str, outlet: str, ts: datetime) -> MemberArticle:
    return MemberArticle(
        article_id=aid,
        title=f"title {aid}",
        url=f"https://kuebiko.example/{aid}",
        feed_title=outlet,
        feed_url=f"https://{outlet.lower()}.example/feed",
        host=f"{outlet.lower()}.example",
        importance="high",
        category="cyber",
        status="posted",
        anchor_ts=ts,
        summary="Alpha summary.",
        body="Alpha body text with sufficient length for eventnews generation tests.",
        entities=frozenset(),
    )


def _seed_item(repo: RunHistoryRepository, item_id: str, *, current_version: int) -> None:
    repo.create_event_item(
        item_id=item_id,
        origin="live",
        importance="high",
        best_source_tier="major",
        independent_sources=2,
        state_media_count=0,
        unclassified_sources=0,
        first_reported_at=_T0,
        last_reported_at=_T1,
    )
    repo.update_event_item(item_id, {"current_version": current_version, "updated_at": _T1})


def _record(
    repo: RunHistoryRepository, item_id: str, version: int, headline: str, at: datetime
) -> None:
    repo.record_event_version(
        item_id=item_id,
        version=version,
        generated_at=at,
        model="m",
        prompt_version="eventnews-v7",
        headline=headline,
        body_json="{}",
        new_facts_json="[]",
        verified_at=at,
        dropped_lines=0,
        repaired_ids=0,
    )


def test_inverted_versions_prefer_current_version_everywhere(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _seed_item(repo, "ev-inv", current_version=1)
    _record(repo, "ev-inv", 1, "NEW v1 headline", _T1)
    _record(repo, "ev-inv", 2, "STALE v2 headline", _T0)

    versions = repo.list_event_versions("ev-inv")
    assert [v.version for v in versions] == [1, 2]
    assert versions[0].headline == "NEW v1 headline"

    latest = repo.latest_event_versions(["ev-inv"])
    assert latest["ev-inv"].version == 1
    assert latest["ev-inv"].headline == "NEW v1 headline"

    with repo._connect() as conn:
        conn.execute(
            "INSERT INTO articles (run_id, article_id, title, url, status, created_at)"
            " VALUES (1, 'a1', 't', 'https://kuebiko.example/a1', 'posted', ?)",
            (_T1.isoformat(),),
        )
        conn.execute(
            "INSERT INTO situation_evidence"
            " (situation_id, article_id, polarity, added_at, assessed_at, weak_at)"
            " VALUES ('s1', 'a1', 'neutral', ?, ?, NULL)",
            (_T1.isoformat(), _T1.isoformat()),
        )
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at) VALUES (?, ?, ?)",
            ("ev-inv", "a1", _T1.isoformat()),
        )
    attrs = repo.get_judgment_attrs(["s1"], since=_T0, until=_T1 + timedelta(hours=1))["s1"]
    assert [h.headline for h in attrs.event_headlines] == ["NEW v1 headline"]


def test_zero_current_version_falls_back_to_highest_version(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _seed_item(repo, "ev-zero", current_version=0)
    _record(repo, "ev-zero", 1, "v1", _T0)
    _record(repo, "ev-zero", 2, "v2", _T1)

    assert [v.version for v in repo.list_event_versions("ev-zero")] == [2, 1]
    assert repo.latest_event_versions(["ev-zero"])["ev-zero"].version == 2


def test_prune_protects_version_one_and_current_version(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _seed_item(repo, "ev-prune", current_version=2)
    for v in range(1, VERSION_CAP + 3):
        _record(repo, "ev-prune", v, f"h{v}", _T0 + timedelta(minutes=v))

    kept = {v.version for v in repo.list_event_versions("ev-prune")}
    assert len(kept) == VERSION_CAP
    assert 1 in kept
    assert 2 in kept


@pytest.mark.asyncio
async def test_generate_pending_after_merge_reset_appends_max_plus_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    _seed_item(repo, "ev-m", current_version=0)
    _record(repo, "ev-m", 1, "original v1", _T0)
    _record(repo, "ev-m", 2, "old v2", _T0 + timedelta(hours=1))

    draft = EventNewsDraft(
        headline="regenerated v3",
        bluf="bluf",
        facts=[FactItem(text="f", section="what", paragraph=1, source_index=1)],
    )
    gate = GateResult(
        draft=draft,
        dropped_lines=0,
        repaired_ids=0,
        substituted_ids=0,
        verified=True,
    )

    async def fake_draft(*_: Any, **__: Any) -> EventNewsDraft:
        return draft

    monkeypatch.setattr(gen, "select_members", lambda m: (list(m), []))
    monkeypatch.setattr(gen, "build_prompt", lambda *a, **k: "PROMPT")
    monkeypatch.setattr(gen, "generate_draft", fake_draft)
    monkeypatch.setattr(runner, "_should_generate", lambda *a, **k: True)
    monkeypatch.setattr(runner, "_allowed_identifiers_text", lambda *a, **k: "")
    monkeypatch.setattr(runner, "_rewrite_hints", lambda *a, **k: [])
    monkeypatch.setattr(identifier_gate, "verify_draft", lambda *a, **k: gate)
    monkeypatch.setattr(identifier_gate, "build_member_catalog", lambda *a, **k: {})
    monkeypatch.setattr(quantities, "supporting_texts", lambda *a, **k: [])

    m1 = _member("a1", "OutletA", _T0)
    m2 = _member("a2", "OutletB", _T1)
    snap = ItemState(
        item_id="ev-m",
        first_reported_at=_T0,
        last_reported_at=_T1,
        status="updated",
        importance="high",
        current_version=0,
        member_ids=("a1", "a2"),
    )

    class _LLM:
        model = "fake-n"

    stats = await runner.generate_pending(repo, [(snap, [m1, m2])], lambda: _LLM())  # type: ignore[arg-type, return-value]
    assert stats.generated == 1

    rec = repo.get_event_item("ev-m")
    assert rec is not None and rec.state.current_version == 3
    versions = repo.list_event_versions("ev-m")
    assert [v.version for v in versions] == [3, 2, 1]
    assert {v.version: v.headline for v in versions} == {
        1: "original v1",
        2: "old v2",
        3: "regenerated v3",
    }
