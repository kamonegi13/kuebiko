"""記憶を持つ健全性の所見 (M3: health_findings) の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.ops.findings import Finding, health_findings_enabled, source_sid
from src.storage.run_history import RunHistoryRepository


def test_keeps_first_seen(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "findings.db")
    t1 = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)

    rec1, is_new1 = repo.upsert_finding(
        monitor="collect",
        finding=Finding(
            key="collect.rss_gap",
            severity="warn",
            title="RSS 収集空白 4h",
            detail={"hours": 4},
        ),
        now=t1,
    )
    assert is_new1 is True
    assert rec1.first_seen == t1
    assert rec1.last_seen == t1
    assert rec1.reopen_count == 0

    rec2, is_new2 = repo.upsert_finding(
        monitor="collect",
        finding=Finding(
            key="collect.rss_gap",
            severity="warn",
            title="RSS 収集空白 6h",
            detail={"hours": 6},
        ),
        now=t2,
    )
    assert is_new2 is False
    assert rec2.first_seen == t1
    assert rec2.last_seen == t2
    assert rec2.title == "RSS 収集空白 6h"
    assert rec2.detail == {"hours": 6}
    assert rec2.age_days(t2) == 2


def test_absent_key_is_resolved(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "resolve.db")
    t1 = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 21, 6, 0, tzinfo=UTC)

    repo.upsert_finding(
        monitor="brief",
        finding=Finding(key="brief.missing:morning", severity="critical", title="朝ブリーフ未投稿"),
        now=t1,
    )
    resolved = repo.resolve_missing_findings(monitor="brief", active_keys=set(), now=t2)
    assert len(resolved) == 1
    assert resolved[0].key == "brief.missing:morning"
    assert resolved[0].resolved_at == t2
    assert resolved[0].resolved_by == "auto"
    assert repo.list_findings(state="open") == []
    assert len(repo.list_findings(state="resolved")) == 1


def test_reopen_resets_first_seen(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "reopen.db")
    t1 = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
    t3 = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)

    repo.upsert_finding(
        monitor="collect",
        finding=Finding(key="collect.rss_gap", severity="warn", title="空白"),
        now=t1,
    )
    repo.resolve_missing_findings(monitor="collect", active_keys=set(), now=t2)

    rec, is_new = repo.upsert_finding(
        monitor="collect",
        finding=Finding(key="collect.rss_gap", severity="warn", title="再び空白"),
        now=t3,
    )
    assert is_new is True
    assert rec.first_seen == t3
    assert rec.last_seen == t3
    assert rec.resolved_at is None
    assert rec.reopen_count == 1


def test_ack_manual_resolve_and_purge(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "ops.db")
    t1 = datetime(2026, 9, 1, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 9, 2, 0, 0, tzinfo=UTC)
    t_now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)

    repo.upsert_finding(
        monitor="sources",
        finding=Finding(
            key=f"sources.dead:{source_sid('https://example.invalid/feed')}",
            severity="info",
            title="admin@example.com 向け配信停止",
            detail={"note": "contact admin@example.com"},
        ),
        now=t1,
    )
    rows = repo.list_findings(state="open")
    assert len(rows) == 1
    key = rows[0].key
    assert "admin@example.com" not in rows[0].title
    assert "admin@example.com" not in str(rows[0].detail["note"])

    until = t1 + timedelta(days=7)
    assert repo.ack_finding(key, until=until, note="confirmed") is True
    fetched = repo.get_finding(key)
    assert fetched is not None and fetched.is_acked(t1 + timedelta(days=1)) is True
    assert fetched.is_acked(t1 + timedelta(days=8)) is False

    assert repo.resolve_finding_manual(key, now=t2) is True
    assert repo.resolve_finding_manual(key, now=t2) is False
    assert repo.purge_old_resolved_findings(days=90, now=t_now) == 1
    assert repo.list_findings(state="all") == []


def test_health_findings_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEALTH_FINDINGS", raising=False)
    assert health_findings_enabled() is False
    monkeypatch.setenv("HEALTH_FINDINGS", "1")
    assert health_findings_enabled() is True
    monkeypatch.setenv("HEALTH_FINDINGS", "0")
    assert health_findings_enabled() is False
