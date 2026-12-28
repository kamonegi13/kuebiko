"""M14: 再生フレームワーク (src/replay/variants.py + scripts/replay_generation.py) の単体テスト。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

from src.replay.variants import REPLAY_STEPS


def _load_cli() -> Any:
    script = Path(__file__).resolve().parents[2] / "scripts" / "replay_generation.py"
    spec = importlib.util.spec_from_file_location("replay_generation", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["replay_generation"] = mod
    spec.loader.exec_module(mod)
    return mod


cli = _load_cli()


def _sample_eventnews_item() -> dict[str, Any]:
    return {
        "item_key": "ev-test-001",
        "members": [
            {
                "article_id": "a1",
                "title": "Vendor patches CVE-2026-12345",
                "url": "https://example.invalid/1",
                "feed_title": "Security News",
                "published_at": "2026-12-27T01:00:00+00:00",
                "created_at": "2026-12-27T01:05:00+00:00",
                "summary": "Vendor released a patch for CVE-2026-12345.",
                "body": (
                    "Vendor released a security patch for CVE-2026-12345 affecting Gateway 2.1."
                ),
                "importance": "high",
            },
            {
                "article_id": "a2",
                "title": "Follow-up on CVE-2026-12345",
                "url": "https://example.invalid/2",
                "feed_title": "CERT Feed",
                "published_at": "2026-12-27T03:00:00+00:00",
                "created_at": "2026-12-27T03:05:00+00:00",
                "summary": "CERT confirms CVE-2026-12345 patch availability.",
                "body": "CERT issued an advisory confirming the patch for CVE-2026-12345.",
                "importance": "high",
            },
        ],
    }


def test_event_news_a_vs_a_byte_identical(tmp_path: Path) -> None:
    """A 対 A で組み立てた event_news プロンプトがバイト単位で完全に一致する。"""
    item = _sample_eventnews_item()
    in_path = tmp_path / "items.jsonl"
    in_path.write_text(json.dumps(item, ensure_ascii=False) + "\n", encoding="utf-8")
    out_dir = tmp_path / "out"

    rc = cli.main(
        [
            "--step",
            "event_news",
            "--input",
            str(in_path),
            "--a",
            "",
            "--b",
            "",
            "--dry-run",
            "--out",
            str(out_dir),
        ]
    )
    assert rc == 0
    report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    assert report["count"] == 1
    assert report["a_equals_b_count"] == 1

    pairs = [
        json.loads(line)
        for line in (out_dir / "pairs.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(pairs) == 1
    assert pairs[0]["sha_a"] == pairs[0]["sha_b"]
    assert pairs[0]["a_equals_b"] is True


def test_event_news_score_counts_fields() -> None:
    """event_news の機械採点が JSON パースと行数・空判定を返す。"""
    spec = REPLAY_STEPS["event_news"]
    item = _sample_eventnews_item()
    prompt = spec.rebuild(item)
    output = json.dumps(
        {
            "headline": "CVE-2026-12345 に対するパッチ公開",
            "bluf": "ベンダーがパッチを公開した。",
            "key_points": ["ベンダーが CVE-2026-12345 のパッチを公開"],
            "facts": [
                {
                    "text": "ベンダーがパッチを公開した。",
                    "source_index": 1,
                    "paragraph": 1,
                    "section": "response",
                    "anchor": "released a security patch",
                    "subject": "Vendor",
                    "date": "2026-12-27",
                    "date_role": "report",
                }
            ],
            "caveats": [],
            "unknowns": [],
        },
        ensure_ascii=False,
    )
    scores = spec.score(prompt, output)
    assert scores["parsed_ok"] == 1.0
    assert scores["facts_count"] == 1.0
    assert scores["unknowns_empty"] == 1.0
    assert scores["caveats_empty"] == 1.0


def test_all_m14_steps_registered_and_score() -> None:
    """M14 移行 3: 事象ニュース以外の全 step が登録され、rebuild / score が動作する。"""
    expected = {
        "event_news",
        "article_summary",
        "triage",
        "judgment_classify",
        "pir_llm_judge",
        "pir_daily_focus",
        "pir_spotlight",
        "synthesis_analysis",
        "synthesis_narrative",
        "event_kind",
        "detect_claim_write",
        "title_translate",
    }
    assert expected.issubset(set(REPLAY_STEPS))

    jp = REPLAY_STEPS["judgment_classify"].rebuild(
        {
            "title": "Vendor patches CVE-2026-99999",
            "body": "The vendor patched CVE-2026-99999 today.",
            "source": "Vendor Advisory",
            "published_at": "2026-12-27",
        }
    )
    assert "CVE-2026-99999" in jp

    tk = REPLAY_STEPS["title_translate"].score("prompt", "見出しの日本語訳")
    assert tk["parsed_ok"] == 1.0

    ek = REPLAY_STEPS["event_kind"].score("prompt", json.dumps({"kind": "other"}))
    assert ek["parsed_ok"] == 1.0
    assert ek["kind_is_other"] == 1.0
