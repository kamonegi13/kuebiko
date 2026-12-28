"""CT-04 claim_support 意味の関門のテスト。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.config_loader import AppConfig
from src.semantic_gates.claim_support import (
    CLAIM_SUPPORT,
    MAX_EXCERPT_CHARS,
    MAX_EXCERPTS,
    SUPPORTED,
    claim_support_inputs,
    judge_claim_support,
)
from src.semantic_gates.store import DecisionStore
from src.storage.run_history import RunHistoryRepository


def test_question_contains_claim_and_excerpts() -> None:
    """問いの文面に結論文と根拠抜粋が入る。"""
    inputs = claim_support_inputs("A社に侵入した。", ["攻撃者はA社への侵入を試みたが失敗した。"])
    q = CLAIM_SUPPORT.question(inputs)
    assert "A社に侵入した。" in q
    assert "攻撃者はA社への侵入を試みたが失敗した。" in q


async def test_no_excerpts_returns_none(tmp_path: Path) -> None:
    """抜粋が空ならモデルを呼ばずに None を返す。"""
    repo = RunHistoryRepository(db_path=tmp_path / "cs.db")
    store = DecisionStore(repo)
    called = False

    async def _probe(*_args: Any, **_kwargs: Any) -> dict[str, float]:
        nonlocal called
        called = True
        return {SUPPORTED: 1.0}

    res = await judge_claim_support(
        "rev-1",
        "結論文",
        ["", "   "],
        config=AppConfig(),
        store=store,
        model="m",
        probe=_probe,
    )
    assert res is None
    assert called is False


def test_excerpts_are_capped() -> None:
    """抜粋は最大 MAX_EXCERPTS 件、各行 MAX_EXCERPT_CHARS 字以内に収まる。"""
    long_items = [f"item-{i}-" + ("あ" * 400) for i in range(MAX_EXCERPTS + 5)]
    inputs = claim_support_inputs("結論文", long_items)
    lines = inputs["excerpts"].splitlines()
    assert len(lines) == MAX_EXCERPTS
    for line in lines:
        assert len(line.removeprefix("- ")) <= MAX_EXCERPT_CHARS
