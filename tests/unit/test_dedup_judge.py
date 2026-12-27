"""cluster 帯の救済網 — duplicate と確答したときだけ skip する一方向の関門。

⭐ 実測 (2026-09-03): cluster 帯 (cos>=0.78) の 10.2% が別内容 (同一ベンダの
別製品など)。Recall 重視の任務原則により、different / unclear / 判定失敗は
すべて取込へ倒す。
"""

from __future__ import annotations

from typing import cast

import pytest

from src.pipeline.dedup_judge import DuplicateVerdict, is_duplicate
from src.tools.llm_client import LLMClient


class _Llm:
    model = "test"

    def __init__(self, verdict: str | None):
        self._verdict = verdict

    async def generate_structured(self, *a, **k):  # type: ignore[no-untyped-def]
        if self._verdict is None:
            raise RuntimeError("落ちた")
        return DuplicateVerdict(verdict=self._verdict, reason="r")


@pytest.mark.asyncio
async def test_confirmed_duplicate_allows_the_skip() -> None:
    got = await is_duplicate(
        cast(LLMClient, _Llm("duplicate")),
        skipped_title="同じ記事",
        skipped_feed="媒体",
        matched_title="同じ記事",
    )
    assert got is True


@pytest.mark.asyncio
async def test_different_content_is_rescued() -> None:
    """同一ベンダの別製品 → different → 取込へ (実測の主因 class)。"""
    got = await is_duplicate(
        cast(LLMClient, _Llm("different")),
        skipped_title="Oracle WebLogic の脆弱性",
        skipped_feed="媒体",
        matched_title="Oracle HTTP Server の脆弱性",
    )
    assert got is False


@pytest.mark.asyncio
async def test_unclear_and_failure_fall_toward_ingestion() -> None:
    """判定できない・判定が落ちた → None (呼び手は取込へ倒す。Recall 優先)。"""
    assert (
        await is_duplicate(
            cast(LLMClient, _Llm("unclear")),
            skipped_title="a",
            skipped_feed="f",
            matched_title="b",
        )
        is None
    )
    assert (
        await is_duplicate(
            cast(LLMClient, _Llm(None)),
            skipped_title="a",
            skipped_feed="f",
            matched_title="b",
        )
        is None
    )


def test_dedup_cluster_judge_has_own_step_without_task_marker() -> None:
    """triage 借用をやめ、triage と同じティア・timeout の専用 step で、印は付けない。"""
    from src.tools.model_tiers import STEP_REGISTRY, Step
    from src.tools.task_prefix import TASK_MARKERS

    assert STEP_REGISTRY[Step.DEDUP_CLUSTER_JUDGE] == STEP_REGISTRY[Step.TRIAGE]
    assert Step.DEDUP_CLUSTER_JUDGE not in TASK_MARKERS


@pytest.mark.asyncio
async def test_failure_is_logged_with_reason_and_falls_toward_ingestion() -> None:
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        got = await is_duplicate(
            cast(LLMClient, _Llm(None)), skipped_title="a", skipped_feed="f", matched_title="b"
        )
    assert got is None
    failed = [e for e in logs if e["event"] == "dedup_cluster_judge_failed"]
    assert len(failed) == 1 and failed[0]["reason"] == "RuntimeError"


@pytest.mark.asyncio
async def test_cluster_skip_flag_off_keeps_hard_and_passes_cluster_and_intra_cluster(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DEDUP_CLUSTER_SKIP=0: 永続・intra_batch とも cluster 帯は流すが hard 帯は skip する。"""
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from src.pipeline.filters import _filter_semantic_duplicates, cluster_skip_enabled
    from src.tools.article_model import Article

    monkeypatch.setenv("DEDUP_CLUSTER_SKIP", "0")
    assert cluster_skip_enabled() is False

    class _Embedder:
        async def embed(self, text: str) -> SimpleNamespace:
            if "hard" in text:
                return SimpleNamespace(model="m", vector=[1.0, 0.0])
            if "intra_dup" in text:
                # cluster_one([0, 1]) と cos=0.85 (cluster 帯、hard 帯未満)
                return SimpleNamespace(model="m", vector=[0.5267827, 0.85])
            return SimpleNamespace(model="m", vector=[0.0, 1.0])

    class _Repo:
        def find_similar_embedding(
            self, vec: list[float], *, model: str, threshold: float, window_hours: int
        ) -> tuple[str, float] | None:
            if threshold >= 0.92 and vec[0] >= 0.99:
                return ("h_hard", 1.0)
            if threshold < 0.92:
                return ("h_cluster", 0.85)
            return None

        def get_seen_url(self, url_hash: str) -> None:
            return None

    def _art(aid: str, title: str) -> Article:
        return Article(
            id=aid,
            url=f"https://example.com/{aid}",
            title=title,
            summary_html="",
            published=datetime.now(UTC),
            feed_title="feed",
            feed_url="https://example.com/feed",
            source_type="rss",
        )

    arts = [
        _art("a1", "cluster_one"),
        _art("a2", "intra_dup_same_cluster_band"),
        _art("a3", "hard_exact"),
    ]
    surv, skipped, _embs, skipped_ids, recs = await _filter_semantic_duplicates(
        arts,
        _Repo(),  # type: ignore[arg-type]
        _Embedder(),  # type: ignore[arg-type]
        threshold_hard=0.92,
        threshold_cluster=0.78,
        window_hours_hard=168,
        window_hours_cluster=48,
        cluster_judge=None,
    )
    assert [a.id for a in surv] == ["a1", "a2"]
    assert skipped == 1
    assert skipped_ids == ["a3"]
    assert [r.tier for r in recs] == ["hard"]
