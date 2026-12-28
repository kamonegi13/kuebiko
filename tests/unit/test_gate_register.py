"""AN-13 生成 Step × 失敗の型の関門登録簿のテスト。"""

from __future__ import annotations

import importlib
from typing import Any

from src.tools.gate_register import FAILURE_MODES, GATES, GENERATING_STEPS, Missing, NotApplicable


def _import_dotted(ref: str) -> Any:
    mod_name, sep, attr = ref.partition(":")
    assert sep == ":", f"module:function 形式ではありません: {ref!r}"
    obj: Any = importlib.import_module(mod_name)
    for part in attr.split("."):
        assert hasattr(obj, part), f"{ref!r} の {part!r} が見つかりません"
        obj = getattr(obj, part)
    return obj


def test_every_generating_step_is_registered() -> None:
    """すべての文章生成 Step が GATES に載り、7 つの失敗の型すべてを宣言している。"""
    for step in GENERATING_STEPS:
        assert step in GATES, f"Step {step} が GATES にありません"
        row = GATES[step]
        for fm in FAILURE_MODES:
            assert fm in row, f"{step}.{fm} が GATES にありません"
            entry = row[fm]
            assert isinstance(entry, (str, NotApplicable, Missing))
            if isinstance(entry, NotApplicable):
                assert entry.reason.strip(), f"{step}.{fm} の NotApplicable に理由がありません"


def test_registered_gate_is_importable() -> None:
    """GATES に文字列で書かれた全 "module:function" が import できる。"""
    for step, row in GATES.items():
        for fm, entry in row.items():
            if isinstance(entry, str):
                fn = _import_dotted(entry)
                assert callable(fn), f"{step}.{fm} -> {entry!r} が呼び出し可能ではありません"
