"""要約の基準 v8r5 (s27 の教師用、2026-11-28)。

v8r4 の写しで importance 節だけを変えたこと・本番の読み込み経路に入っていないことを固定する
(docs/replay_prereg/rubric_v8r5_importance.md)。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from src.prompts import rubric_store
from src.prompts.rubric_model import SummarizerRubric, validate_rubric

_PROMPTS = Path(__file__).resolve().parents[2] / "config" / "prompts"


def _load(name: str) -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load((_PROMPTS / name).read_text(encoding="utf-8"))
    return raw


def test_v8r5_yaml_is_valid() -> None:
    rubric = SummarizerRubric.model_validate(_load("summarizer_rubric_v8r5.yaml"))
    assert len(rubric.sections) == 24
    assert validate_rubric(rubric).errors == ()


def test_v8r5_differs_from_v8r4_only_in_importance() -> None:
    old, new = _load("summarizer_rubric_v8r4.yaml"), _load("summarizer_rubric_v8r5.yaml")
    assert old["intro"] == new["intro"]
    assert old["examples"] == new["examples"]
    pairs = zip(old["sections"], new["sections"], strict=True)
    changed = [a["field_id"] for a, b in pairs if a != b]
    assert changed == ["importance"]


def test_v8r5_importance_keeps_v8r4_text_and_adds_jp_split() -> None:
    def body(d: dict[str, Any]) -> str:
        return str(next(s["body"] for s in d["sections"] if s["field_id"] == "importance"))

    old = body(_load("summarizer_rubric_v8r4.yaml"))
    new = body(_load("summarizer_rubric_v8r5.yaml"))
    head, tail = old.split("\n\n  ⚠️ **複数の独立した事案")
    assert new.startswith(head) and new.endswith(tail)
    added = new[len(head) : len(new) - len(tail)]
    assert "外部からの攻撃" in added and "攻撃でない事故" in added and "1 万人以上" in added


def test_v8r5_is_not_wired_into_production() -> None:
    assert "v8r5" not in str(rubric_store.V8R4_PATH)
    assert "v8r5" not in Path(rubric_store.__file__).read_text(encoding="utf-8")
