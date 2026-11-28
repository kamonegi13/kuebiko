from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from src.tools import public_stance_guard as g

PATS = (re.compile(r"架空の立場としては"), re.compile(r"日本の架空組織・運用上"))


def test_drops_only_matching_sentences() -> None:
    text = "A 社が侵害を公表した。架空の立場としては続報を注視する必要がある。件数は不明。"
    out, n = g.strip_text(text, PATS)
    assert n == 1
    assert out == "A 社が侵害を公表した。件数は不明。"


def test_nested_payload_is_copied_not_mutated() -> None:
    payload: dict[str, Any] = {
        "facts": [{"text": "日本の架空組織・運用上は重要である。事実 1。"}],
        "id": "x",
    }
    out, n = g.strip_payload(payload, PATS)
    assert n == 1
    assert out["facts"][0]["text"] == "事実 1。"
    assert payload["facts"][0]["text"].startswith("日本の架空組織")


def test_no_patterns_is_noop() -> None:
    payload = {"a": "架空の立場としては。"}
    out, n = g.strip_payload(payload, ())
    assert (out, n) == (payload, 0)


def test_loads_from_local_overlay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / g.PATTERNS_FILE).write_text("# 注釈\n架空の立場としては\n", encoding="utf-8")
    monkeypatch.setenv("KUEBIKO_LOCAL_CONFIG_DIR", str(tmp_path))
    g.load_patterns.cache_clear()
    try:
        assert [p.pattern for p in g.load_patterns()] == ["架空の立場としては"]
    finally:
        g.load_patterns.cache_clear()


def test_missing_overlay_file_yields_no_patterns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KUEBIKO_LOCAL_CONFIG_DIR", str(tmp_path))
    g.load_patterns.cache_clear()
    try:
        assert g.load_patterns() == ()
    finally:
        g.load_patterns.cache_clear()


def test_scrubs_discord_message_links_by_value() -> None:
    link = "https://discord.com/channels/123/456/789"
    payload = {"recap_text": f"詳細は {link} を参照。", "url": link, "n": 1}
    out, n = g.scrub_internal_links(payload)
    assert n == 2
    assert "discord.com" not in str(out)
    assert out["n"] == 1
