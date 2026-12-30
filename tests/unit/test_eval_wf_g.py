"""WF-G-00: dry-run and deterministic coverage tests for scripts/eval_wf_g.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.eval_wf_g import (
    HarnessConfig,
    build_five_slot_prompt,
    run_g0_deterministic,
    run_harness,
)
from src.tools.citation_contract import END_DATA_MARKER


def test_build_five_slot_prompt_kb_three_arms() -> None:
    p_none = build_five_slot_prompt(
        step="severity_axes",
        title="Acme breach",
        body="Acme Corp suffered an intrusion.",
        kb_card="Acme Corp: JP manufacturing",
        kb_mode="none",
    )
    p_inline = build_five_slot_prompt(
        step="severity_axes",
        title="Acme breach",
        body="Acme Corp suffered an intrusion.",
        kb_card="Acme Corp: JP manufacturing",
        kb_mode="inline",
    )
    p_suffix = build_five_slot_prompt(
        step="severity_axes",
        title="Acme breach",
        body="Acme Corp suffered an intrusion.",
        kb_card="Acme Corp: JP manufacturing",
        kb_mode="suffix",
    )
    assert "Acme Corp: JP manufacturing" not in p_none
    assert "Acme Corp: JP manufacturing" in p_inline
    assert "Acme Corp: JP manufacturing" in p_suffix
    # Inline places KB card BEFORE END_DATA_MARKER; suffix places it AFTER
    assert p_inline.index("Acme Corp: JP manufacturing") < p_inline.index(END_DATA_MARKER)
    assert p_suffix.index("Acme Corp: JP manufacturing") > p_suffix.index(END_DATA_MARKER)


@pytest.mark.asyncio
async def test_eval_wf_g_dry_run_end_to_end(tmp_path: Path) -> None:
    samples = {
        "spotlight_windows": [
            {
                "window_id": "w1",
                "matches": [
                    {
                        "article_id": f"a-{i}",
                        "title": f"Alert {i}",
                        "url": f"https://example.invalid/{i}",
                        "feed_title": "CISA" if i == 0 else "Blog",
                        "feed_url": "https://www.cisa.gov/rss" if i == 0 else "",
                        "importance": "high" if i < 2 else "medium",
                        "created_at": f"2026-12-{(i % 20) + 1:02d}T00:00:00+00:00",
                        "summary": "S" * 500,
                    }
                    for i in range(25)
                ],
                "event_by_aid": {f"a-{i}": f"ev-{i % 10}" for i in range(25)},
                "actors_by_aid": {"a-0": ["APT28"], "a-15": ["Lazarus"]},
                "cves_by_aid": {"a-20": ["CVE-2026-1111"]},
                "meta_by_aid": {},
            }
        ],
        "large_eventnews": [],
        "long_articles": [],
        "single_articles": [
            {
                "article_id": "s1",
                "title": "Test Breach",
                "body": "Body text",
                "kb_card": "Test Org: JP",
            }
        ],
    }
    sample_file = tmp_path / "samples.json"
    sample_file.write_text(json.dumps(samples), encoding="utf-8")
    cfg = HarnessConfig(
        stage="all",
        samples_path=sample_file,
        out_dir=tmp_path / "out",
        model="gemma4:26b",
        ollama_url="http://localhost:11434",
        bridge_url="http://127.0.0.1:8010",
        usage_tag="test_tag",
        max_cost_usd=1.0,
        dry_run=True,
        resume=False,
    )
    rep = await run_harness(cfg)
    assert rep["dry_run"] is True
    assert rep["g0"]["spotlight"]["n_windows"] == 1
    assert rep["g0"]["spotlight"]["mean_diverse_event_cov"] == 1.0
    assert rep["g1_g2"]["dry_run"] is True
    assert rep["g3_select"]["dry_run"] is True
    assert (tmp_path / "out" / "dry_run_report.json").exists()


def test_run_g0_empty_samples_safe() -> None:
    rep = run_g0_deterministic({})
    assert rep["spotlight"]["n_windows"] == 0
    assert rep["event_news"]["n_events"] == 0
    assert rep["long_articles"]["n_articles"] == 0
