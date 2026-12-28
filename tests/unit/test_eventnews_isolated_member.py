"""IN-18 孤立記事検出 (isolated_members / EVENTNEWS_ISOLATED_MEMBER) の単体テスト。"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.eventnews import generator as gen
from src.eventnews import mixed_signal, runner
from src.eventnews.models import EventNewsDraft, FactItem, ItemState, MemberArticle


def test_isolated_middle_member_is_returned() -> None:
    """a-b, a-c が 0.5 未満で b-c が 0.5 以上なら、孤立した a だけが返る。"""
    probs = {("a", "b"): 0.1, ("a", "c"): 0.2, ("b", "c"): 0.85}
    assert mixed_signal.isolated_members(["a", "b", "c"], "c", probs) == ("a",)


def test_newest_member_is_never_isolated() -> None:
    """最新の記事は他と低くても孤立扱いしない (正しい続報を落とさないため)。"""
    probs = {("a", "b"): 0.9, ("a", "c"): 0.1, ("b", "c"): 0.15}
    assert mixed_signal.isolated_members(["a", "b", "c"], "c", probs) == ()


def test_two_member_item_returns_empty() -> None:
    """記事 2 本の項目では孤立検出を行わない。"""
    probs = {("a", "b"): 0.05}
    assert mixed_signal.isolated_members(["a", "b"], "b", probs) == ()


def test_missing_probes_return_empty() -> None:
    """対の答えが半分未満しかない記事は判定しない。"""
    probs = {("a", "b"): 0.1, ("b", "c"): 0.9, ("b", "d"): 0.9, ("c", "d"): 0.9}
    # a は 3 本中 1 本としか probe が無い (1 < 1.5)
    assert mixed_signal.isolated_members(["a", "b", "c", "d"], "d", probs) == ()


def test_all_isolated_returns_empty() -> None:
    """最新以外の全記事が孤立に当たる場合は空を返す。"""
    probs = {("a", "b"): 0.1, ("a", "c"): 0.2, ("b", "c"): 0.15}
    assert mixed_signal.isolated_members(["a", "b", "c"], "c", probs) == ()


@pytest.mark.asyncio
async def test_excluded_member_stays_in_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    """exclude モードで外した記事は生成入力から外れるが、item.members (出典一覧) には残る。"""
    monkeypatch.setenv("EVENTNEWS_ISOLATED_MEMBER", "exclude")
    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "0")
    t0 = datetime(2026, 12, 26, 1, 0, tzinfo=UTC)

    def _m(aid: str, dt: datetime) -> MemberArticle:
        return MemberArticle(
            article_id=aid,
            title=f"Title {aid}",
            summary=f"Summary {aid}",
            body=f"Body text for {aid}",
            url=f"https://ex.com/{aid}",
            feed_title=f"Feed-{aid}",
            feed_url="https://ex.com/rss",
            host="ex.com",
            anchor_ts=dt,
            importance="high",
            category="breach",
            status="posted",
            entities=frozenset(),
        )

    members = [
        _m("a1", t0),
        _m("a2", t0 + timedelta(hours=1)),
        _m("a3", t0 + timedelta(hours=2)),
    ]
    snap = ItemState(
        item_id="ev-iso",
        status="new",
        importance="high",
        member_ids=("a1", "a2", "a3"),
        first_reported_at=t0,
        last_reported_at=t0 + timedelta(hours=2),
        current_version=0,
    )
    item = runner._LiveItem(snapshot=snap, members=list(members))
    monkeypatch.setattr(
        mixed_signal,
        "load_pair_same_probs",
        lambda repo, ids: {("a1", "a2"): 0.1, ("a1", "a3"): 0.1, ("a2", "a3"): 0.9},
    )

    seen_selected: list[str] = []

    async def _fake_generate(selected: Any, allowed: Any, llm: Any, **kw: Any) -> EventNewsDraft:
        seen_selected.extend(m.article_id for m in selected)
        return EventNewsDraft(
            headline="見出し",
            bluf="要約",
            key_points=[],
            facts=[
                FactItem(text="侵害が確認された。", source_index=1, paragraph=1, section="what")
            ],
            discrepancies=[],
            caveats=[],
            unknowns=[],
        )

    monkeypatch.setattr(gen, "generate_draft", _fake_generate)

    class _Repo:
        def atomic(self) -> Any:
            return nullcontext()

        def max_event_version(self, item_id: str) -> int:
            return 0

        def record_event_version(self, **kw: Any) -> None:
            pass

        def update_event_item(self, item_id: str, updates: dict[str, Any]) -> None:
            pass

        def record_generation_input(self, **kw: Any) -> None:
            pass

    class _LLM:
        model = "test-model"

    await runner._generate_version(
        _Repo(),  # type: ignore[arg-type]
        item,
        _LLM(),  # type: ignore[arg-type]
        t0 + timedelta(hours=3),
        "{}",
    )
    assert seen_selected == ["a2", "a3"]
    # 項目の一員 (出典一覧) には a1 が残ったまま
    assert [m.article_id for m in item.members] == ["a1", "a2", "a3"]
    assert item.snapshot.member_ids == ("a1", "a2", "a3")
