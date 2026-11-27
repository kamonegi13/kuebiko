"""旧定義の残骸 (T7): legacy テンプレートと seed の時間軸の節が本番の規則と同文であること。"""

from __future__ import annotations

from pathlib import Path

import yaml

from src.cti.judgment_classifier import _PROMPT_TEMPLATE_LEGACY

SEED = Path(__file__).resolve().parents[2] / "config/prompts/judgment_rubric.yaml"


def _seed_time_axes() -> str:
    data = yaml.safe_load(SEED.read_text(encoding="utf-8"))
    sections = data.get("sections") or data["fields"]
    return str(next(s for s in sections if s["field_id"] == "time_axes")["body"])


def test_seed_time_axes_uses_the_production_rule() -> None:
    body = _seed_time_axes()
    assert "報道日で埋めない" in body
    assert "reported は使わない" in body
    assert "basis=reported" not in body


def test_legacy_template_time_axes_matches_seed() -> None:
    assert _seed_time_axes() in _PROMPT_TEMPLATE_LEGACY
