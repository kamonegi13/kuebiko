"""翻訳失敗のモデル別記録とモデル切替時の再試行テスト (JB-17)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.tools.llm_client import LLMClient, LLMResponse
from src.ui.services.body_translate_backlog import run_body_translate_backlog

_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


class _StubLLM(LLMClient):
    def __init__(self, model_name: str, reply: str = "これは日本語に翻訳された本文です。") -> None:
        self._model_name = model_name
        self._reply = reply

    @property
    def model(self) -> str:
        return self._model_name

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        think: bool | None = None,
    ) -> LLMResponse:
        del prompt, system, temperature, max_tokens, think
        return LLMResponse(text=self._reply, model=self._model_name)

    async def generate_structured(
        self,
        prompt: str,
        schema: Any,
        system: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
        think: bool | None = None,
        max_attempts: int = 2,
    ) -> Any:
        del prompt, schema, system, temperature, max_tokens, think, max_attempts
        raise NotImplementedError


def _seed_article(repo: RunHistoryRepository, aid: str) -> None:
    rid = repo.start_run(RunRecord(started_at=_NOW, pipeline="rss", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=rid,
            article_id=aid,
            title=f"Title {aid}",
            url=f"https://example.invalid/{aid}",
            importance="high",
            status="posted",
            created_at=datetime.now(UTC) - timedelta(minutes=5),
        )
    )
    repo.update_article_body(
        aid,
        "Threat actors deployed new malware targeting critical infrastructure networks worldwide.",
    )


@pytest.mark.asyncio
async def test_reset_on_model_change(tmp_path: Path) -> None:
    """旧モデルで打ち切りになった記事は、別モデルで実行すると印が消え再試行される (JB-17)。"""
    repo = RunHistoryRepository(db_path=tmp_path / "ta_reset.db")
    _seed_article(repo, "art-old")
    for _ in range(6):
        repo.record_translate_failure("art-old", "TranslationEchoError", when=_NOW, model="old:v1")

    # 旧モデルのままでは打ち切りで選ばれない
    assert repo.list_articles_untranslated(backoff=True, now=_NOW) == []

    # 新モデルで実行すると印が消えて翻訳される
    stats = await run_body_translate_backlog(repo=repo, llm=_StubLLM("new:v2"))
    assert stats["reset"] == 1
    assert stats["translated"] == 1
    assert repo.get_translate_attempt("art-old") is None


@pytest.mark.asyncio
async def test_same_model_keeps_giveup(tmp_path: Path) -> None:
    """同じモデルのままなら打ち切り印は残る (model='' の古い行も自動では消さない)。"""
    repo = RunHistoryRepository(db_path=tmp_path / "ta_same.db")
    _seed_article(repo, "art-same")
    _seed_article(repo, "art-legacy")
    for _ in range(6):
        repo.record_translate_failure("art-same", "TranslationEchoError", when=_NOW, model="cur:v1")
        repo.record_translate_failure("art-legacy", "TranslationEchoError", when=_NOW, model="")

    stats = await run_body_translate_backlog(repo=repo, llm=_StubLLM("cur:v1"))
    assert stats["reset"] == 0
    assert stats["picked"] == 0
    assert repo.get_translate_attempt("art-same") is not None
    assert repo.get_translate_attempt("art-legacy") is not None


def test_queue_monitor_reports_translate_gave_up_and_pending_refetch(tmp_path: Path) -> None:
    """JB-17: 翻訳打ち切り (>=20/7d) と再取得待ち (>14d) を M3 所見で出す。"""
    from src.ops.monitors.queue import check_queue

    repo = RunHistoryRepository(db_path=tmp_path / "queue_jb17.db")
    for i in range(20):
        for _ in range(3):
            repo.record_translate_failure(
                f"t-{i}", "TranslationEchoError", when=_NOW - timedelta(days=1), model="m1"
            )
    rid = repo.start_run(RunRecord(started_at=_NOW, pipeline="rss", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=rid,
            article_id="stump-old",
            title="old stump",
            url="https://example.invalid/stump",
            status="posted",
            created_at=_NOW - timedelta(days=20),
            body_source="feed_summary",
        )
    )

    findings = check_queue(repo, _NOW)
    by_key = {f.key: f for f in findings}
    assert "queue.translate_gave_up" in by_key
    assert by_key["queue.translate_gave_up"].detail == {"count_7d": 20, "total": 20}
    assert "queue.pending_refetch" in by_key
    assert by_key["queue.pending_refetch"].detail["count"] == 1
    assert int(by_key["queue.pending_refetch"].detail["oldest_days"]) >= 20
