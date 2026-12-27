"""Tests for briefing field controls (IN-06 SUMMARY_ANALYST_NOTE)."""

from __future__ import annotations

import pytest

from src.pipeline.briefing import _clean_analyst_note, summary_analyst_note_enabled


def test_note_dropped_when_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """IN-06: SUMMARY_ANALYST_NOTE defaults to 0 (drop); setting 1 preserves analyst_note."""
    monkeypatch.delenv("SUMMARY_ANALYST_NOTE", raising=False)
    assert summary_analyst_note_enabled() is False
    assert _clean_analyst_note("国内組織でも確認が望まれる。") is None

    monkeypatch.setenv("SUMMARY_ANALYST_NOTE", "1")
    assert summary_analyst_note_enabled() is True
    assert _clean_analyst_note("国内組織でも確認が望まれる。") == "国内組織でも確認が望まれる。"
