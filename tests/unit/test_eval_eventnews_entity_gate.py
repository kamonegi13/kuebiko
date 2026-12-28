"""帰属の関門の採点スクリプト (scripts/eval_eventnews_entity_gate.py)。合成の入力のみ。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scripts.archive.research.eval_eventnews_entity_gate import main, match_quote, opus_heavy, score

LINES = [("facts", 0, "Acme Corp が侵害を公表した。"), ("facts", 1, "Globex が停止した。")]


def test_match_quote_by_containment_and_ratio() -> None:
    assert match_quote("Globex が停止", LINES) == ("facts", 1)
    assert match_quote("Acme Corp が侵害を公表したとする", LINES) == ("facts", 0)
    assert match_quote("まったく別の文", LINES) is None


def _confirm(kind: str, verdict: str, quote: str, arm: str = "n20") -> dict[str, Any]:
    return {
        "id": "1",
        "run_no": 1,
        "asked": [{"id": "A-f0", "arm": arm, "quote": quote, "kind": kind}],
        "items": [{"id": "A-f0", "verdict": verdict}],
    }


def test_opus_heavy_filters_arm_and_verdict() -> None:
    lines = {("1", "1"): LINES}
    recs = [
        _confirm("出典ずれ", "重い違反", "Globex が停止"),
        _confirm("出典ずれ", "軽い違反", "Acme Corp が侵害"),
        _confirm("出典ずれ", "重い違反", "Acme Corp が侵害", arm="n19"),
        _confirm("行為者・対象の誤り", "重い違反", "見出しの文"),
    ]
    heavy, unmatched = opus_heavy(recs, "n20", lines)
    assert heavy == {("1", "1", "facts", 1): {"出典ずれ"}}
    assert unmatched == {"行為者・対象の誤り": 1}


def test_score_counts_recall_and_unconfirmed() -> None:
    flagged = {
        ("1", "1", "facts", 1): {"entity_unsupported", "entity_unsupported:other_source"},
        ("1", "1", "facts", 0): {"entity_far_from_anchor", "entity_far_from_anchor:term"},
    }
    heavy = {("1", "1", "facts", 1): {"出典ずれ"}, ("1", "1", "facts", 2): {"行為者・対象の誤り"}}
    out = score(flagged, heavy)
    assert out["any"]["lines_flagged"] == 2
    assert out["any"]["on_target_heavy"] == 1
    assert out["any"]["unconfirmed"] == 1
    assert out["any"]["recall_target"] == 0.5
    assert out["entity_unsupported"]["on_target_by_type"] == {
        "行為者・対象の誤り": 0,
        "出典ずれ": 1,
    }


def _write(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    return path


def test_main_end_to_end_with_raw_anchored(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    item = {
        "id": "1",
        "input": {
            "members": [
                {
                    "article_id": "a",
                    "title": "t",
                    "feed_title": "F",
                    "anchor_ts": "2026-11-01T00:00:00+00:00",
                },
                {
                    "article_id": "b",
                    "title": "t",
                    "feed_title": "G",
                    "anchor_ts": "2026-11-01T01:00:00+00:00",
                },
            ]
        },
        "bodies": {
            "a": {"body": "Acme Corp disclosed a breach on Monday after an audit."},
            "b": {"body": "Globex Inc reported a separate outage on Tuesday."},
        },
    }
    raw = {
        "headline": "h",
        "bluf": "b",
        "facts": [
            {
                "text": "Globex が侵害を公表した。",
                "source_index": 1,
                "paragraph": 1,
                "section": "what",
                "anchor": "Acme Corp disclosed a breach on Monday",
            }
        ],
    }
    out = {"id": "1", "run_no": 1, "raw_anchored": json.dumps(raw, ensure_ascii=False)}
    rec = _confirm("出典ずれ", "重い違反", "Globex が侵害を公表した")
    code = main(
        [
            "--items", str(_write(tmp_path / "i.jsonl", [item])),
            "--outputs", str(_write(tmp_path / "o.jsonl", [out])),
            "--confirm", str(_write(tmp_path / "c.jsonl", [rec])),
            "--arm", "n20",
        ]
    )  # fmt: skip
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["proximity_measured"] is True
    assert report["by_kind"]["entity_unsupported:other_source"]["on_target_heavy"] == 1
    assert report["by_kind"]["any"]["recall_target"] == 1.0


def test_main_scores_v8_subject_gate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """v8 の生成物 (行に subject) は主体の関門も採点する。報道側の助言 → 被害企業の告知の型。"""
    item = {
        "id": "1",
        "input": {
            "members": [
                {
                    "article_id": "a",
                    "title": "t",
                    "feed_title": "F",
                    "anchor_ts": "2026-11-01T00:00:00+00:00",
                }
            ]
        },
        "bodies": {
            "a": {
                "body": "Acme Corp disclosed a breach on Monday. "
                "Users are advised to reset their passwords."
            }
        },
    }
    row = {
        "text": "同社は利用者にパスワードの変更を呼びかけている。",
        "source_index": 1,
        "paragraph": 1,
        "section": "action",
        "anchor": "Users are advised to reset their passwords",
        "subject": "[記事]",
    }
    raw = {"headline": "h", "bluf": "b", "facts": [row]}
    out = {"id": "1", "run_no": 1, "raw_anchored": raw}
    rec = _confirm(
        "行為者・対象の誤り", "重い違反", "同社は利用者にパスワードの変更を呼びかけている"
    )
    code = main(
        [
            "--items", str(_write(tmp_path / "i.jsonl", [item])),
            "--outputs", str(_write(tmp_path / "o.jsonl", [out])),
            "--confirm", str(_write(tmp_path / "c.jsonl", [rec])),
            "--arm", "n20",
        ]
    )  # fmt: skip
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["by_kind"]["subject_mismatch:article"]["on_target_heavy"] == 1
    assert report["by_kind"]["any"]["recall_target"] == 1.0
