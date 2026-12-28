"""scripts/content_audit_sample.py のテスト (くり返す内容の監査)。"""

from __future__ import annotations

import csv
import importlib.util
import sqlite3
import sys
from pathlib import Path
from typing import Any


def _load_sample() -> Any:
    script = Path(__file__).resolve().parents[2] / "scripts" / "content_audit_sample.py"
    spec = importlib.util.spec_from_file_location("content_audit_sample", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["content_audit_sample"] = mod
    spec.loader.exec_module(mod)
    return mod


cas = _load_sample()


def _seed_sqlite(db_path: Path) -> None:
    con = sqlite3.connect(str(db_path))
    con.executescript(
        """
        CREATE TABLE articles (
            id TEXT PRIMARY KEY,
            title TEXT,
            body TEXT,
            body_ja TEXT,
            importance TEXT,
            status TEXT,
            duplicate_of TEXT,
            created_at TEXT
        );
        CREATE TABLE event_items (
            id TEXT PRIMARY KEY,
            merged_into TEXT,
            member_count INTEGER,
            current_version INTEGER
        );
        CREATE TABLE event_item_versions (
            item_id TEXT,
            version INTEGER,
            prompt_version TEXT,
            model TEXT,
            generated_at TEXT
        );
        CREATE TABLE situations (
            situation_id TEXT PRIMARY KEY,
            merged_into TEXT
        );
        CREATE TABLE situation_revisions (
            situation_id TEXT,
            created_at TEXT
        );
        CREATE TABLE status_synthesis (
            id TEXT PRIMARY KEY,
            period_type TEXT,
            llm_model TEXT,
            generated_at TEXT
        );
        CREATE TABLE pir_spotlight (
            id TEXT PRIMARY KEY,
            llm_model TEXT,
            generated_at TEXT
        );
        CREATE TABLE generation_inputs (
            id TEXT PRIMARY KEY,
            step TEXT,
            model TEXT,
            recorded_at TEXT
        );
        CREATE TABLE daily_briefs (
            id TEXT PRIMARY KEY,
            slot TEXT,
            generated_at TEXT
        );
        """
    )
    long_body = "SECRET_BODY_TEXT " * 80
    for i in range(40):
        day = 10 + (i % 10)
        title = f"日本語タイトル SECRET_TITLE_{i}" if i % 2 == 0 else f"English SECRET_TITLE_{i}"
        imp = "high" if i % 3 == 0 else "medium"
        con.execute(
            "INSERT INTO articles VALUES (?, ?, ?, ?, ?, 'posted', NULL, ?)",
            (
                f"art-{i:03d}",
                title,
                long_body,
                f"日本語訳 {i}" if i < 20 else "",
                imp,
                f"2026-12-{day:02d}T00:00:00+00:00",
            ),
        )
    for i in range(5):
        con.execute("INSERT INTO event_items VALUES (?, NULL, 3, 1)", (f"ev-{i}",))
        con.execute(
            "INSERT INTO event_item_versions VALUES (?, 1, 'v9-slim', 'n21b', ?)",
            (f"ev-{i}", "2026-12-15T00:00:00+00:00"),
        )
    con.commit()
    con.close()


def test_same_arguments_give_same_ids(tmp_path: Path) -> None:
    """同じ引数で 2 回流すと完全に同じ ID の見本になる。"""
    db = tmp_path / "audit.db"
    _seed_sqlite(db)
    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"

    argv_common = [
        "--since",
        "2026-12-01T00:00:00+00:00",
        "--until",
        "2026-12-25T00:00:00+00:00",
        "--db",
        str(db),
    ]
    assert cas.main([*argv_common, "--out", str(out1)]) == 0
    assert cas.main([*argv_common, "--out", str(out2)]) == 0

    assert (out1 / "sample.csv").read_text(encoding="utf-8") == (out2 / "sample.csv").read_text(
        encoding="utf-8"
    )
    assert (out1 / "sheet.csv").read_text(encoding="utf-8") == (out2 / "sheet.csv").read_text(
        encoding="utf-8"
    )


def test_output_has_ids_only(tmp_path: Path) -> None:
    """書き出す CSV には ID・層・版・モデルだけがあり、記事本文や題が含まれない。"""
    db = tmp_path / "audit.db"
    _seed_sqlite(db)
    out = tmp_path / "out"
    assert (
        cas.main(
            [
                "--since",
                "2026-12-01T00:00:00+00:00",
                "--until",
                "2026-12-25T00:00:00+00:00",
                "--db",
                str(db),
                "--out",
                str(out),
            ]
        )
        == 0
    )

    sample_text = (out / "sample.csv").read_text(encoding="utf-8")
    sheet_text = (out / "sheet.csv").read_text(encoding="utf-8")
    for text in (sample_text, sheet_text):
        assert "SECRET_BODY_TEXT" not in text
        assert "SECRET_TITLE_" not in text

    with (out / "sample.csv").open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    group_a = [r for r in rows if r["group"] == "A"]
    assert len(group_a) == 30
    assert any(r["group"] == "B" for r in rows)
    assert any(r["group"] == "E" for r in rows)
