"""scripts/read_content_gate_hits.py のテスト (M13 有効化の線の手順 2)。"""

from __future__ import annotations

import csv
import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.content_gates.record import EVENT
from src.storage.run_history import RunHistoryRepository, RunRecord

_SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts/read_content_gate_hits.py"


def _load_script() -> Any:
    spec = importlib.util.spec_from_file_location("read_content_gate_hits", _SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_check_option_exports_csv_with_target_and_source(tmp_path: Path) -> None:
    """--check 指定で該当検査器だけ md5 順に CSV 出力し、記事の文と本文を引ける。"""
    mod = _load_script()
    db_path = tmp_path / "hits.db"
    out_csv = tmp_path / "out.csv"
    repo = RunHistoryRepository(db_path=db_path)
    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    repo.start_run(RunRecord(started_at=now, pipeline="p", dry_run=False, triggered_by="manual"))
    with repo._connect() as conn:
        conn.execute(
            "INSERT INTO articles"
            " (run_id, article_id, title, summary, body, url, status, created_at)"
            " VALUES (1, 'art-1', 'T1', 'S1 summary text', 'Body excerpt 1',"
            " 'https://a', 'posted', ?)",
            (now.isoformat(),),
        )
    repo.record_shadow_events(
        [
            (
                EVENT,
                now.isoformat(),
                json.dumps(
                    {
                        "check": "summary_event_weekday",
                        "product": "article_summary",
                        "item_ref": "art-1",
                        "field_name": "summary",
                        "rule": "weekday_mismatch",
                        "detail": "body=Thu saved=Fri",
                        "detail_hash": "abcdef123456",
                    }
                ),
            ),
            (
                EVENT,
                now.isoformat(),
                json.dumps(
                    {
                        "check": "other_check",
                        "product": "article_summary",
                        "item_ref": "art-1",
                        "field_name": "summary",
                        "rule": "other",
                        "detail": "",
                        "detail_hash": "000000000000",
                    }
                ),
            ),
        ]
    )

    rc = mod.main(
        [
            "--check",
            "summary_event_weekday",
            "--limit",
            "10",
            "--db-path",
            str(db_path),
            "--output",
            str(out_csv),
        ]
    )
    assert rc == 0
    rows = list(csv.reader(out_csv.read_text(encoding="utf-8").splitlines()))
    assert tuple(rows[0]) == mod.CSV_COLUMNS
    assert len(rows) == 2
    assert rows[1][0] == "art-1"
    assert rows[1][2] == "weekday_mismatch"
    assert rows[1][4] == "S1 summary text"
    assert rows[1][5] == "Body excerpt 1"
