"""救済の後段化の shadow (2026-11-28、D4 O2)。"""

from __future__ import annotations

import pytest

import src.pipeline.loop_priority as lp
from src.pipeline.loop_priority import defer_mode


def test_defer_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(lp.DEFER_FLAG, raising=False)
    assert defer_mode() == "off"
    monkeypatch.setenv(lp.DEFER_FLAG, "shadow")
    assert defer_mode() == "shadow"
    # 適用 (=1) は未実装: shadow 扱いに倒す
    monkeypatch.setenv(lp.DEFER_FLAG, "1")
    assert defer_mode() == "shadow"
