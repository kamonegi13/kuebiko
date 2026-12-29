"""ローカル KB 健全性監視 (src/ops/monitors/kb_health.py / KB-1-01) の単体テスト。"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.cti.org_normalizer import NORM_VERSION
from src.ops.finding_runner import MONITORS
from src.ops.monitors.kb_health import check_kb_health
from src.storage.kb_schema import ensure_kb_schema
from src.storage.run_history import RunHistoryRepository


def _repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(tmp_path / "test.db")


def test_kb_health_registered_in_monitors() -> None:
    assert any(m.name == "kb_health" for m in MONITORS)


def test_ensure_kb_schema_is_idempotent() -> None:
    con = sqlite3.connect(":memory:")
    ensure_kb_schema(con, dialect="sqlite")
    ensure_kb_schema(con, dialect="sqlite")
    tables = {
        r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    expected = {
        "geo_cities",
        "geo_admin1",
        "kb_entities",
        "kb_aliases",
        "kb_entity_domains",
        "kb_relations",
        "kb_meta",
        "kb_snapshots",
        "article_kb_provenance",
    }
    assert expected <= tables


def test_kb_health_clean_before_initial_ingest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """初回投入前 (kb_meta 0 行・NTA 旗 0) は誤報を出さない。"""
    monkeypatch.setenv("KB_NTA_FALLBACK", "0")
    repo = _repo(tmp_path)
    now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    findings = check_kb_health(repo, now, nta_path=tmp_path / "missing.sqlite")
    assert findings == []


def test_kb_health_detects_empty_stale_norm_mismatch_and_collisions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    old_ts = (now - timedelta(days=130)).isoformat()
    fresh_ts = (now - timedelta(days=1)).isoformat()

    with repo._connect() as con:
        con.execute(
            "INSERT INTO kb_meta VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("wikidata", "20260820", NORM_VERSION, 100, "{}", old_ts, "CC0-1.0", ""),
        )
        con.execute(
            "INSERT INTO kb_meta VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "nvd_cpe",
                "20261228",
                "org_match_key:v0",
                50,
                json.dumps({"unreconciled_collisions": 3}),
                fresh_ts,
                "US Govt Public Domain",
                "",
            ),
        )
        con.commit()

    monkeypatch.setenv("KB_NTA_FALLBACK", "1")
    monkeypatch.setenv("READ_ONLY", "0")
    findings = check_kb_health(repo, now, nta_path=tmp_path / "missing.sqlite")
    assert findings is not None
    keys = {f.key for f in findings}
    assert "kb.empty" in keys
    assert "kb.stale:wikidata" in keys
    assert "kb.norm_mismatch:nvd_cpe" in keys
    assert "kb.unreconciled_collision:nvd_cpe" in keys
    assert "kb.nta_missing" in keys

    # READ_ONLY=1 では kb.nta_missing を抑止する (M7)
    monkeypatch.setenv("READ_ONLY", "1")
    ro_findings = check_kb_health(repo, now, nta_path=tmp_path / "missing.sqlite")
    assert ro_findings is not None
    assert "kb.nta_missing" not in {f.key for f in ro_findings}


def test_kb_health_returns_none_when_db_unreadable(tmp_path: Path) -> None:
    """DB 障害・表不在時は None を返し既存所見を誤解消させない。"""
    repo = _repo(tmp_path)
    with repo._connect() as con:
        con.execute("DROP TABLE kb_meta")
        con.commit()
    assert check_kb_health(repo, datetime(2026, 12, 29, 12, 0, tzinfo=UTC)) is None
