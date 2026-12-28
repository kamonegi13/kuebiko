"""synthesis / detect プロンプトの題名上限 (IS-05) の単体テスト。"""

from __future__ import annotations

from pathlib import Path

import jinja2
import pytest

from src.tools.text_budget import summary_trim_steps


def _render_template(name: str, **ctx: object) -> str:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(Path("prompts"))),
        autoescape=False,
        keep_trailing_newline=True,
    )
    return env.get_template(name).render(**ctx)


def test_title_not_cut_at_90_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """IS-05: SUMMARY_TRIM_BOUNDARY に detect_cluster_claim があるとき 90 字で切らない。"""
    monkeypatch.setenv("SUMMARY_TRIM_BOUNDARY", "detect_cluster_claim")
    title = "A" * 120 + "TAIL_MARKER"
    title_limit = 200 if "detect_cluster_claim" in summary_trim_steps() else 90
    rendered = _render_template(
        "synthesis/detect_cluster_claim.j2",
        period_label="2026-12-28",
        active_titles=[],
        pir_context=[],
        strict_rules=True,
        input_v2=True,
        title_limit=title_limit,
        articles=[
            {
                "article_id": "art-1",
                "title": title,
                "feed_title": "TestFeed",
                "importance": "high",
                "summary": "summary",
            }
        ],
    )
    assert "TAIL_MARKER" in rendered


def test_title_cut_at_90_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """IS-05: SUMMARY_TRIM_BOUNDARY=none のとき detect_cluster_claim は既定 90 字で切る。"""
    monkeypatch.setenv("SUMMARY_TRIM_BOUNDARY", "none")
    title = "A" * 120 + "TAIL_MARKER"
    title_limit = 200 if "detect_cluster_claim" in summary_trim_steps() else 90
    rendered = _render_template(
        "synthesis/detect_cluster_claim.j2",
        period_label="2026-12-28",
        active_titles=[],
        pir_context=[],
        strict_rules=True,
        input_v2=True,
        title_limit=title_limit,
        articles=[
            {
                "article_id": "art-1",
                "title": title,
                "feed_title": "TestFeed",
                "importance": "high",
                "summary": "summary",
            }
        ],
    )
    assert "TAIL_MARKER" not in rendered
