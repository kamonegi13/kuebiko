"""台帳駆動バッチ purge (src/storage/registry_purge.py) の単体テスト (M10 移行3)。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.storage.data_registry import Retention, TableEntry, load_data_registry
from src.storage.registry_purge import (
    cutoff_for_entry,
    purge_by_registry,
    purge_by_registry_detailed,
)


def _entry(
    name: str,
    *,
    days: int | None = 30,
    column: str | None = "ts",
    purge: str = "registry",
) -> TableEntry:
    return TableEntry(
        name=name,
        purpose="prod",
        disposition="keep",
        retention=Retention(days=days, column=column, purge=purge),  # type: ignore[arg-type]
        linked_flag=None,
        writers=(),
        readers=(),
        reader_scope="src",
    )


def test_purge_deletes_only_older_rows_in_batches(tmp_path: Path) -> None:
    """保持期限より古い行だけをバッチ単位で削除し、新しい行と上限到達検知が機能する。"""
    db = tmp_path / "purge.db"
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    old_ts = (now - timedelta(days=40)).isoformat()
    fresh_ts = (now - timedelta(days=5)).isoformat()

    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE demo_logs (id INTEGER PRIMARY KEY, ts TEXT NOT NULL)")
    conn.executemany(
        "INSERT INTO demo_logs (ts) VALUES (?)",
        [(old_ts,)] * 7 + [(fresh_ts,)] * 3,
    )
    conn.commit()
    conn.close()

    # batch_size=3 なら 3 + 3 + 1 の 3 バッチで全 7 件を消し、backlog には入らない
    outcome = purge_by_registry_detailed(
        {"demo_logs": _entry("demo_logs", days=30, column="ts")},
        now=now,
        db_path=db,
        batch_size=3,
        max_batches=10,
    )
    assert outcome.deleted == {"demo_logs": 7}
    assert outcome.backlog == ()
    assert outcome.failed == {}

    conn = sqlite3.connect(db)
    remaining = conn.execute("SELECT COUNT(*) FROM demo_logs").fetchone()[0]
    conn.close()
    assert remaining == 3


def test_purge_reports_backlog_when_max_batches_reached(tmp_path: Path) -> None:
    """max_batches に達すると backlog に表名が記録される。"""
    db = tmp_path / "backlog.db"
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    old_ts = (now - timedelta(days=60)).isoformat()

    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE big_logs (id INTEGER PRIMARY KEY, ts TEXT NOT NULL)")
    conn.executemany("INSERT INTO big_logs (ts) VALUES (?)", [(old_ts,)] * 6)
    conn.commit()
    conn.close()

    outcome = purge_by_registry_detailed(
        {"big_logs": _entry("big_logs", days=30, column="ts")},
        now=now,
        db_path=db,
        batch_size=2,
        max_batches=2,
    )
    assert outcome.deleted == {"big_logs": 4}
    assert outcome.backlog == ("big_logs",)


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("bad-table", "ts"),
        ("demo; DROP TABLE x", "ts"),
        ("demo_logs", "bad col"),
        ("demo_logs", "123col"),
        ("DemoLogs", "ts"),
    ],
)
def test_purge_rejects_bad_identifier(tmp_path: Path, table: str, column: str) -> None:
    """英小文字・数字・アンダースコア以外の識別子は SQL 実行前に ValueError で拒否する。"""
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="識別子"):
        purge_by_registry(
            {table: _entry(table, days=30, column=column)},
            now=now,
            db_path=tmp_path / "unused.db",
        )


def test_purge_continues_after_table_error(tmp_path: Path) -> None:
    """1 表が SQL エラーで失敗しても残りの表の purge は続行し、失敗表を記録する。"""
    db = tmp_path / "err.db"
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    old_ts = (now - timedelta(days=90)).isoformat()

    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE good_logs (id INTEGER PRIMARY KEY, ts TEXT NOT NULL)")
    conn.execute("INSERT INTO good_logs (ts) VALUES (?)", (old_ts,))
    conn.commit()
    conn.close()

    outcome = purge_by_registry_detailed(
        {
            "aaa_missing_table": _entry("aaa_missing_table", days=30, column="ts"),
            "good_logs": _entry("good_logs", days=30, column="ts"),
        },
        now=now,
        db_path=db,
    )
    assert "aaa_missing_table" in outcome.failed
    assert outcome.deleted["aaa_missing_table"] == 0
    assert outcome.deleted["good_logs"] == 1


def test_event_edge_records_cutoff_matches_date_string() -> None:
    """event_edge_records.derived_at の切り捨て値は YYYY-MM-DD の日付文字列。"""
    tables, _ = load_data_registry()
    now = datetime(2026, 12, 28, 12, 34, 56, tzinfo=UTC)
    expected = (now - timedelta(days=180)).date().isoformat()
    assert cutoff_for_entry(tables["event_edge_records"], now) == expected
