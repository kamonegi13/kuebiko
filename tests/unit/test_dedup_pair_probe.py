"""配信直前の重複判定の抑止を定義 v2 の問いで確かめる (DEDUP_PAIR_PROBE、2026-11-27)。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from src.eventnews.pair_probe import definition_question
from src.pipeline import dedup_pair_probe as dp


@dataclass(frozen=True)
class _Rec:
    title: str
    summary: str


class _Repo:
    def __init__(self, recs: dict[str, _Rec]) -> None:
        self._recs = recs

    def get_articles_by_ids(self, ids: list[str]) -> dict[str, Any]:
        return {i: self._recs[i] for i in ids if i in self._recs}


_REPO = _Repo({"root": _Rec("根の題", "根の要約")})


async def _run(probs: dict[str, float] | None, *, prior: str | None = "root") -> bool:
    with patch.object(dp, "probe_choice", AsyncMock(return_value=probs)):
        return await dp.should_release(
            _REPO,
            art_id="new",
            title="新の題",
            summary="新の要約",
            prior_article_id=prior,
            failure_reason="content_dedup: x",
            config=object(),  # type: ignore[arg-type]  # probe_choice を差し替えるので中身は使わない
        )


@pytest.mark.asyncio
async def test_flag_off_never_calls_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(dp.MODE_ENV, raising=False)
    fake = AsyncMock(return_value={"同一": 0.0})
    with patch.object(dp, "probe_choice", fake):
        assert not await dp.should_release(
            _REPO,
            art_id="n",
            title="",
            summary="",
            prior_article_id="root",
            failure_reason="",
            config=object(),  # type: ignore[arg-type]
        )
    fake.assert_not_awaited()


@pytest.mark.asyncio
async def test_shadow_logs_but_keeps_suppression(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(dp.MODE_ENV, "shadow")
    assert not await _run({"同一": 0.1, "系統": 0.1, "包含": 0.1, "別": 0.7})


@pytest.mark.asyncio
async def test_on_releases_only_low_same(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(dp.MODE_ENV, "1")
    assert await _run({"同一": 0.1, "別": 0.9})
    assert not await _run({"同一": 0.9, "別": 0.1})


@pytest.mark.asyncio
async def test_missing_root_or_failed_probe_keeps_suppression(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(dp.MODE_ENV, "1")
    assert not await _run({"同一": 0.0}, prior="absent")
    assert not await _run(None)
    assert not await _run({"同一": 0.0}, prior=None)


@pytest.mark.asyncio
async def test_probe_exception_keeps_suppression(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(dp.MODE_ENV, "1")
    with patch.object(dp, "probe_choice", AsyncMock(side_effect=RuntimeError("x"))):
        assert not await dp.should_release(
            _REPO,
            art_id="n",
            title="",
            summary="",
            prior_article_id="root",
            failure_reason="",
            config=object(),  # type: ignore[arg-type]
        )


def test_question_puts_new_article_first() -> None:
    q = definition_question(("新の題", "新の要約"), ("根の題", "根の要約"))
    assert q.index("新の題") < q.index("根の題")


@pytest.mark.asyncio
async def test_question_v3_uses_v3_probe_and_default_stays_v2(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(dp.MODE_ENV, "1")
    monkeypatch.delenv(dp.QUESTION_ENV, raising=False)
    assert dp.question_version() == "v2"
    v2 = AsyncMock(return_value={"同一": 0.9, "別": 0.1})
    v3 = AsyncMock(return_value={"同一": 0.1, "系統": 0.6, "包含": 0.1, "別": 0.2})
    with patch.object(dp, "probe_choice", v2), patch.object(dp, "probe_pair_v3", v3):
        assert not await dp.should_release(
            _REPO,
            art_id="n",
            title="新",
            summary="s",
            prior_article_id="root",
            failure_reason="content_dedup: x",
            config=object(),  # type: ignore[arg-type]
        )
    v2.assert_awaited_once()
    v3.assert_not_awaited()
    monkeypatch.setenv(dp.QUESTION_ENV, "v3")
    assert dp.question_version() == "v3"
    v2.reset_mock()
    with patch.object(dp, "probe_choice", v2), patch.object(dp, "probe_pair_v3", v3):
        assert await dp.should_release(
            _REPO,
            art_id="n",
            title="新",
            summary="s",
            prior_article_id="root",
            failure_reason="content_dedup: x",
            config=object(),  # type: ignore[arg-type]
        )
    v2.assert_not_awaited()
    v3.assert_awaited_once()
    assert v3.await_args is not None
    args = v3.await_args.args
    assert args[0].title == "新" and args[1].title == "根の題"


def test_question_version_unknown_value_falls_back_to_v2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(dp.QUESTION_ENV, "bogus")
    assert dp.question_version() == "v2"
