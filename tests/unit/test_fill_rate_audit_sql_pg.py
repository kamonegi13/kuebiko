"""週次 fill-rate 監査の全指標 SQL が PostgreSQL 翻訳を通る (2026-11-28 監査 P0-3)。

``translate_sql`` は ``substr(col, 1, 10)`` を ``to_char(col, ...)`` に書き換えるが、created_at が
TEXT の表では PG で失敗し、9 指標が 4 週間 (通知なしで) 沈黙していた。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

from src.storage.db_backend import translate_sql
from src.ui.services import fill_rate_audit as fra
from src.ui.services.fill_rate_audit import METRICS, collect_weekly_cells, fetch_daily_rows

pytestmark = [
    pytest.mark.pg,
    pytest.mark.skipif(os.environ.get("KUEBIKO_PG_TESTS") != "1", reason="set KUEBIKO_PG_TESTS=1"),
]


class _Recorder:
    """execute の SQL を記録するだけの接続 (行は空)。"""

    def __init__(self) -> None:
        self.sqls: list[str] = []

    def execute(self, sql: str, params: Any = ()) -> _Recorder:
        self.sqls.append(sql)
        return self

    def fetchall(self) -> list[Any]:
        return []


def test_metric_sql_has_no_to_char_after_translation() -> None:
    rec = _Recorder()
    for metric in METRICS:
        fetch_daily_rows(rec, metric, "2026-01-01")

    assert len(rec.sqls) == len(METRICS)
    for sql in rec.sqls:
        assert "to_char(" not in translate_sql(sql)


def test_feed_body_health_sql_has_no_to_char_after_translation() -> None:
    rec = _Recorder()
    fra.fetch_feed_body_health_rows(rec, "2026-01-01")

    assert all("to_char(" not in translate_sql(s) for s in rec.sqls)


def test_collect_weekly_cells_reports_failed_metrics_and_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broken = METRICS[1].key
    rolled: list[bool] = []

    def fake_fetch(con: Any, metric: Any, since: str) -> list[tuple[str, int, int]]:
        if metric.key == broken:
            raise RuntimeError("boom")
        return [("2026-11-02", 10, 5)]

    class _Con:
        def rollback(self) -> None:
            rolled.append(True)

    monkeypatch.setattr(fra, "fetch_daily_rows", fake_fetch)
    failures: list[str] = []

    cells = collect_weekly_cells(_Con(), now=datetime(2026, 11, 28, tzinfo=UTC), failures=failures)

    assert failures == [broken]
    assert broken not in cells
    assert len(cells) == len(METRICS) - 1
    assert rolled == [True]


@pytest.fixture(scope="module")
def pg_dsn() -> Iterator[str]:
    """使い捨ての postgres:16 (本番の DB には触れない)。docker が無ければ skip。"""
    if shutil.which("docker") is None:
        pytest.skip("docker が無い")
    name = f"kuebiko-test-pg-{uuid.uuid4().hex[:8]}"
    port = "55439"
    run = subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD=t",
         "-p", f"127.0.0.1:{port}:5432", "postgres:16-alpine"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if run.returncode != 0:
        pytest.skip("postgres:16 を起動できない")
    try:
        import psycopg

        dsn = f"postgresql://postgres:t@127.0.0.1:{port}/postgres"
        # 公式イメージは初期化用の一時サーバを止めてから本起動する。ready の行が 2 回出るまで待つ
        for _ in range(120):
            logs = subprocess.run(
                ["docker", "logs", name], capture_output=True, text=True, check=False
            )
            ready = (logs.stdout + logs.stderr).count("ready to accept connections")
            if ready >= 2:
                try:
                    psycopg.connect(dsn).close()
                    break
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(0.5)
        else:
            pytest.skip("postgres が起動しない")
        yield dsn
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


def test_all_metrics_run_on_real_postgres(pg_dsn: str) -> None:
    import psycopg

    from src.storage.pg_schema import get_schema_sql

    # 先に走るテストが読み取り専用の既定 (PGOPTIONS 等) を残しても書けるよう、明示で読み書きにする
    with psycopg.connect(
        pg_dsn, autocommit=True, options="-c default_transaction_read_only=off"
    ) as conn:
        conn.execute(get_schema_sql())
        for metric in METRICS:
            rec = _Recorder()
            fetch_daily_rows(rec, metric, "2026-01-01")
            params: list[object] = [metric.status, "2026-01-01", *(metric.categories or ())]
            conn.execute(translate_sql(rec.sqls[0]), params).fetchall()
