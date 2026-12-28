"""EVENTNEWS_REWRITE_MODE (drop_first / always) の単体テスト (IN-14)。"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any

import pytest

from src.eventnews import generator as gen
from src.eventnews import runner
from src.eventnews.models import EventNewsDraft, FactItem, ItemState, MemberArticle


class _FakeRepo:
    def __init__(self) -> None:
        self.versions: list[dict[str, Any]] = []
        self.rejects: list[dict[str, Any]] = []

    def atomic(self) -> Any:
        return nullcontext()

    def max_event_version(self, item_id: str) -> int:
        return 0

    def record_event_version(self, **kw: Any) -> None:
        self.versions.append(kw)

    def update_event_item(self, item_id: str, updates: dict[str, Any]) -> None:
        pass

    def record_draft_reject(self, **kw: Any) -> None:
        self.rejects.append(kw)

    def record_generation_input(self, **kw: Any) -> None:
        pass


class _FakeLLM:
    model = "test-model"


def _make_item(body1: str, body2: str) -> runner._LiveItem:
    now = datetime(2026, 12, 28, 1, 0, tzinfo=UTC)
    m1 = MemberArticle(
        article_id="a1",
        title="Incident report",
        summary="Summary 1",
        body=body1,
        url="https://ex.com/1",
        feed_title="Feed1",
        feed_url="https://ex.com/rss",
        host="ex.com",
        anchor_ts=now,
        importance="high",
        category="breach",
        status="posted",
        entities=frozenset(),
    )
    m2 = MemberArticle(
        article_id="a2",
        title="Follow-up report",
        summary="Summary 2",
        body=body2,
        url="https://ex.com/2",
        feed_title="Feed2",
        feed_url="https://ex.com/rss2",
        host="ex.com",
        anchor_ts=now,
        importance="high",
        category="breach",
        status="posted",
        entities=frozenset(),
    )
    snap = ItemState(
        item_id="ev-1",
        status="new",
        importance="high",
        member_ids=("a1", "a2"),
        first_reported_at=now,
        last_reported_at=now,
        current_version=0,
    )
    return runner._LiveItem(snapshot=snap, members=[m1, m2])


def _fact(text: str, idx: int = 1) -> FactItem:
    return FactItem(text=text, source_index=idx, paragraph=1, section="what")


@pytest.mark.asyncio
async def test_drop_first_keeps_draft_without_second_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """drop_first で悪い 1 行を落としても 5 行以上残れば 2 回目の LLM 呼び出しをしない。"""
    monkeypatch.setenv("EVENTNEWS_REWRITE_MODE", "drop_first")
    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "0")
    item = _make_item("金融機関を狙う攻撃が確認され詳細調査中。", "別媒体も同様の被害を報じた。")
    draft = EventNewsDraft(
        headline="攻撃発生",
        bluf="金融機関への攻撃が確認された。",
        key_points=[],
        facts=[
            _fact("被害件数は 876543 件に上ると報じられた。"),
            _fact("複数の金融機関が対象となった。"),
            _fact("攻撃はランサムウェアによるものだった。"),
            _fact("原因の調査が続けられている。"),
            _fact("関連機関への通知が行われた。"),
            _fact("影響範囲の確認が進んでいる。", idx=2),
        ],
        discrepancies=[],
        caveats=[],
        unknowns=[],
    )
    calls = 0

    async def _fake_generate(*a: Any, **kw: Any) -> EventNewsDraft:
        nonlocal calls
        calls += 1
        return draft

    monkeypatch.setattr(gen, "generate_draft", _fake_generate)
    repo = _FakeRepo()
    gate, _ = await runner._generate_version(
        repo,  # type: ignore[arg-type]
        item,
        _FakeLLM(),  # type: ignore[arg-type]
        datetime(2026, 12, 28, 1, 0, tzinfo=UTC),
        "{}",
    )
    assert calls == 1
    assert gate is not None
    assert len(gate.draft.facts) == 5
    assert repo.rejects == []


@pytest.mark.asyncio
async def test_falls_back_to_rewrite_below_five_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    """drop_first で落とした結果 5 行未満に減る場合は従来どおり書き直す。"""
    monkeypatch.setenv("EVENTNEWS_REWRITE_MODE", "drop_first")
    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "0")
    item = _make_item("金融機関を狙う攻撃が確認された。", "別媒体も報じた。")
    draft1 = EventNewsDraft(
        headline="攻撃発生",
        bluf="金融機関への攻撃が確認された。",
        key_points=[],
        facts=[
            _fact("被害件数は 876543 件に上ると報じられた。"),
            _fact("対象は金融機関だった。"),
            _fact("調査が続く。", idx=2),
        ],
        discrepancies=[],
        caveats=[],
        unknowns=[],
    )
    draft2 = draft1.model_copy(
        update={
            "facts": [
                _fact("新たなランサムウェアが金融機関を標的にした。"),
                _fact("影響範囲の調査が続く。", idx=2),
            ]
        }
    )
    calls = 0

    async def _fake_generate(*a: Any, **kw: Any) -> EventNewsDraft:
        nonlocal calls
        calls += 1
        return draft1 if calls == 1 else draft2

    monkeypatch.setattr(gen, "generate_draft", _fake_generate)
    repo = _FakeRepo()
    gate, _ = await runner._generate_version(
        repo,  # type: ignore[arg-type]
        item,
        _FakeLLM(),  # type: ignore[arg-type]
        datetime(2026, 12, 28, 1, 0, tzinfo=UTC),
        "{}",
    )
    assert calls == 2
    assert gate is not None
    assert len(repo.rejects) == 1


@pytest.mark.asyncio
async def test_missing_identifier_only_keeps_all_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    """識別子の抜けだけが理由のとき、drop_first は 1 行も落とさず草稿をそのまま採用する。"""
    monkeypatch.setenv("EVENTNEWS_REWRITE_MODE", "drop_first")
    monkeypatch.setenv("EVENTNEWS_COVERAGE_REWRITE", "1")
    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "0")
    item = _make_item("CVE-2026-99999 affects product X.", "Patch released for product X.")
    draft = EventNewsDraft(
        headline="製品 X の修正",
        bluf="製品 X に修正版が公開された。",
        key_points=[],
        facts=[
            _fact("製品 X の脆弱性に対する修正が公開された。"),
            _fact("管理者への適用が推奨されている。", idx=2),
        ],
        discrepancies=[],
        caveats=[],
        unknowns=[],
    )
    calls = 0

    async def _fake_generate(*a: Any, **kw: Any) -> EventNewsDraft:
        nonlocal calls
        calls += 1
        return draft

    monkeypatch.setattr(gen, "generate_draft", _fake_generate)
    repo = _FakeRepo()
    gate, _ = await runner._generate_version(
        repo,  # type: ignore[arg-type]
        item,
        _FakeLLM(),  # type: ignore[arg-type]
        datetime(2026, 12, 28, 1, 0, tzinfo=UTC),
        "{}",
    )
    assert calls == 1
    assert gate is not None
    assert len(gate.draft.facts) == 2


def test_short_draft_without_drops_is_kept() -> None:
    """keep_draft: 5 行未満でも 1 行も落ちていなければ True、1 行でも落ちれば False。"""
    assert runner.keep_draft(3, 3) is True
    assert runner.keep_draft(3, 2) is False
    assert runner.keep_draft(6, 5) is True
    assert runner.keep_draft(6, 4) is False


@pytest.mark.asyncio
async def test_always_mode_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """既定の always モードでは 5 行以上残る場合でも従来どおり書き直しが走る。"""
    monkeypatch.delenv("EVENTNEWS_REWRITE_MODE", raising=False)
    monkeypatch.setenv("EVENTNEWS_SPLIT_DISCREPANCY", "0")
    copied = "セキュリティ企業は複数の金融機関を狙う新たなランサムウェア攻撃を確認したと発表した。"
    item = _make_item(copied, "別媒体も報じた。")
    draft1 = EventNewsDraft(
        headline="攻撃発生",
        bluf="金融機関への攻撃が確認された。",
        key_points=[],
        facts=[
            _fact(copied),
            _fact("複数の金融機関が対象となった。"),
            _fact("攻撃はランサムウェアによるものだった。"),
            _fact("原因の調査が続けられている。"),
            _fact("関連機関への通知が行われた。"),
            _fact("影響範囲の確認が進んでいる。", idx=2),
        ],
        discrepancies=[],
        caveats=[],
        unknowns=[],
    )
    draft2 = draft1.model_copy(
        update={"facts": [_fact("新たな攻撃が確認された。"), _fact("調査が進む。", idx=2)]}
    )
    calls = 0

    async def _fake_generate(*a: Any, **kw: Any) -> EventNewsDraft:
        nonlocal calls
        calls += 1
        return draft1 if calls == 1 else draft2

    monkeypatch.setattr(gen, "generate_draft", _fake_generate)
    repo = _FakeRepo()
    gate, _ = await runner._generate_version(
        repo,  # type: ignore[arg-type]
        item,
        _FakeLLM(),  # type: ignore[arg-type]
        datetime(2026, 12, 28, 1, 0, tzinfo=UTC),
        "{}",
    )
    assert calls == 2
    assert gate is not None
    assert len(repo.rejects) == 1
