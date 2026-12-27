"""朝夕ブリーフの構造化 payload と契約ファイル (DA-19) の整合テスト。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.digest.brief_payload import build_brief_payload
from src.pipeline import runners

_CONTRACT_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "contracts" / "daily_brief_payload.json"
)


def test_runner_payload_keys_match_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """build_brief_payload + _with_channel_blocks の最上位キーが契約 JSON と一致する。"""
    contract = json.loads(_CONTRACT_PATH.read_text(encoding="utf-8"))
    expected_all = set(contract["keys"])
    optional = set(contract["optional"])
    required = expected_all - optional

    monkeypatch.setattr(runners, "_safe_other_channels", lambda _h: {"alert": 2, "japan_watch": 1})
    monkeypatch.setattr(
        runners,
        "_safe_alert_digest",
        lambda _h: {
            "counts": {"alert": 2, "vuln": 1, "japan_watch": 1},
            "events": [{"event_id": "ev-1", "headline": "事案 A", "articles": 2, "is_japan": True}],
            "event_total": 1,
        },
    )

    base = build_brief_payload(syn_record=None, sections=[])
    full: dict[str, Any] = runners._with_channel_blocks(base, 24)  # noqa: SLF001
    assert set(full.keys()) == expected_all

    # optional ブロックが None のときは必須キーのみ残る
    monkeypatch.setattr(runners, "_safe_other_channels", lambda _h: None)
    monkeypatch.setattr(runners, "_safe_alert_digest", lambda _h: None)
    minimal = runners._with_channel_blocks(base, 13)  # noqa: SLF001
    assert set(minimal.keys()) == required
