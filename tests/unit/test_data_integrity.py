"""データ層の整合性点検 (src/ops/data_integrity.py) の単体テスト (M10 移行5)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.ops.data_integrity import check_data_integrity
from src.ops.finding_runner import MONITORS
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord


def _insert_event(
    repo: RunHistoryRepository,
    item_id: str,
    *,
    importance: str = "medium",
    merged_into: str | None = None,
) -> None:
    now = datetime.now(UTC).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_items (id, importance, status, origin,"
            " first_reported_at, last_reported_at, created_at, updated_at, merged_into)"
            " VALUES (?, ?, 'active', 'live', ?, ?, ?, ?, ?)",
            (item_id, importance, now, now, now, now, merged_into),
        )


def _insert_article(repo: RunHistoryRepository, article_id: str) -> None:
    run_id = repo.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="p", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            title=article_id,
            url=f"https://example.com/{article_id}",
            status="posted",
        )
    )


def test_clean_db_returns_no_findings(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "clean.db")
    findings = check_data_integrity(repo, datetime(2026, 12, 28, tzinfo=UTC))
    assert findings == []


def test_monitor_is_registered() -> None:
    assert "data_integrity" in {m.name for m in MONITORS}


def test_reports_item_without_members(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "empty_ev.db")
    _insert_event(repo, "ev-empty")
    findings = check_data_integrity(repo, datetime(2026, 12, 28, tzinfo=UTC))
    assert findings is not None
    by_key = {f.key: f for f in findings}
    assert "data.event_item_without_members" in by_key
    assert by_key["data.event_item_without_members"].detail == {"count": 1, "ids": "ev-empty"}


def test_reports_decision_whose_roots_differ(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "merge_diff.db")
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    _insert_article(repo, "a1")
    _insert_article(repo, "a2")
    _insert_event(repo, "ev-t")
    _insert_event(repo, "ev-a")  # merged_into が外れている (根が食い違う)
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at, join_signal)"
            " VALUES ('ev-t', 'a1', ?, 'seed'), ('ev-a', 'a2', ?, 'seed')",
            (now.isoformat(), now.isoformat()),
        )
        conn.execute(
            "INSERT INTO event_merge_decisions"
            " (target_id, absorbed_id, decided_at, run_kind, edges_json, edge_count,"
            "  rescued, flags_json)"
            " VALUES ('ev-t', 'ev-a', ?, 'hourly', '[]', 1, 0, '{}')",
            ((now - timedelta(days=2)).isoformat(),),
        )

    findings = check_data_integrity(repo, now)
    assert findings is not None
    by_key = {f.key: f for f in findings}
    assert "data.merge_not_applied" in by_key
    assert by_key["data.merge_not_applied"].detail == {"count": 1, "ids": "ev-a"}


def test_chained_merge_target_is_not_flagged(tmp_path: Path) -> None:
    """統合先が後で別の事象へ吸収された場合、両方の根は同じなので誤検知しない。"""
    repo = RunHistoryRepository(db_path=tmp_path / "chain.db")
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    _insert_article(repo, "a1")
    _insert_event(repo, "ev-root")
    _insert_event(repo, "ev-mid", merged_into="ev-root")
    _insert_event(repo, "ev-leaf", merged_into="ev-mid")
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at, join_signal)"
            " VALUES ('ev-root', 'a1', ?, 'seed')",
            (now.isoformat(),),
        )
        conn.execute(
            "INSERT INTO event_merge_decisions"
            " (target_id, absorbed_id, decided_at, run_kind, edges_json, edge_count,"
            "  rescued, flags_json)"
            " VALUES ('ev-mid', 'ev-leaf', ?, 'hourly', '[]', 1, 0, '{}')",
            ((now - timedelta(days=1)).isoformat(),),
        )

    findings = check_data_integrity(repo, now)
    assert findings == []


def test_reports_empty_importance_orphans_unregistered_and_expired_backup(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "mixed.db")
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    _insert_article(repo, "a1")
    _insert_event(repo, "ev-no-imp", importance="")
    import yaml

    from src.storage.data_registry import DEFAULT_PATH

    reg_data = yaml.safe_load(DEFAULT_PATH.read_text(encoding="utf-8"))
    reg_data["backups"] = {"_backup_synthetic_expired_20261120": {"expires": "2027-01-31"}}
    reg_path = tmp_path / "data_registry.yaml"
    reg_path.write_text(yaml.safe_dump(reg_data, allow_unicode=True), encoding="utf-8")

    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at, join_signal)"
            " VALUES ('ev-no-imp', 'a1', ?, 'seed'), ('ev-ghost', 'a1', ?, 'seed')",
            (now.isoformat(), now.isoformat()),
        )
        conn.execute("CREATE TABLE stray_mystery_table (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE _backup_synthetic_expired_20261120 (id INTEGER PRIMARY KEY)")

    # 2027-02-01 は _backup_synthetic_expired_20261120 (expires 2027-01-31) の期限切れ後
    findings = check_data_integrity(repo, datetime(2027, 2, 1, tzinfo=UTC), registry_path=reg_path)
    assert findings is not None
    by_key = {f.key: f for f in findings}
    assert by_key["data.event_importance_empty"].detail == {"count": 1, "ids": "ev-no-imp"}
    assert by_key["data.orphan_rows"].detail["count"] == 1
    assert by_key["data.unregistered_table"].detail == {"count": 1, "ids": "stray_mystery_table"}
    assert by_key["data.backup_table_expired"].detail == {
        "count": 1,
        "ids": "_backup_synthetic_expired_20261120",
    }
