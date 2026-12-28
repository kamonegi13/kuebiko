"""LM-12: Spotlight モデル上書きが build_llm_for_ref (task_prefix / 登録簿検証) を通るテスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import HTTPException

from src.pir.models import Pir, PirConfig
from src.spotlight.models import SpotlightRecord
from src.tools.model_registry import RESIDENT_SLOTS
from src.tools.task_prefix import TaskPrefixClient
from src.ui.api.spotlight import RegenerateRequest, regenerate_spotlight


@pytest.mark.asyncio
async def test_spotlight_override_applies_task_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spotlight のモデル上書きは TaskPrefixClient で包まれ、未登録モデルは 400 で拒否する。"""
    pir = Pir(
        id="pir_test",
        title="Test SIR",
        description="Test description",
        enabled=True,
    )
    monkeypatch.setattr("src.ui.api.spotlight.get_pir_config", lambda: PirConfig(priorities=[pir]))

    captured: list[Any] = []

    async def _fake_generate(
        _pir: Pir, *, llm: Any, period_type: str = "weekly"
    ) -> SpotlightRecord:
        captured.append(llm)
        now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
        return SpotlightRecord(
            pir_id=_pir.id,
            pir_title=_pir.title,
            period_type="weekly",
            period_start=now,
            period_end=now,
            generated_at=now,
            llm_model=llm.model,
            article_count=3,
            headline="見出し",
            outlook="本文",
        )

    monkeypatch.setattr("src.ui.api.spotlight.generate_spotlight", _fake_generate)

    # 1. 常駐 N 枠モデルでの上書きは TaskPrefixClient を通る
    res = await regenerate_spotlight(
        "pir_test",
        RegenerateRequest(period_type="weekly", model=RESIDENT_SLOTS["N"]),
    )
    assert res.pir_id == "pir_test"
    assert len(captured) == 1
    assert isinstance(captured[0], TaskPrefixClient)

    # 2. 未登録モデルは 400 で拒否される
    with pytest.raises(HTTPException) as exc_info:
        await regenerate_spotlight(
            "pir_test",
            RegenerateRequest(period_type="weekly", model="unregistered:99b"),
        )
    assert exc_info.value.status_code == 400
