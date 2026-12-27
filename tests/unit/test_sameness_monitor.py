"""M9(a) 同一事象の不一致監視 (src/ui/services/sameness_monitor.py) の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.assessment.situation_store import SituationStore
from src.ops.finding_runner import MONITORS
from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository
from src.ui.services.sameness_monitor import run_sameness_monitor


def _seed_event(repo: RunHistoryRepository, item_id: str, article_ids: list[str], now: str) -> None:
    with repo._connect() as conn:
        conn.execute(
            "INSERT INTO event_items (id, origin, importance, status, first_reported_at,"
            " last_reported_at, created_at, updated_at)"
            " VALUES (?, 'rss', 'high', 'active', ?, ?, ?, ?)",
            (item_id, now, now, now, now),
        )
        for aid in article_ids:
            conn.execute(
                "INSERT INTO event_item_members (item_id, article_id, joined_at) VALUES (?, ?, ?)",
                (item_id, aid, now),
            )


def test_monitor_registered_in_monitors() -> None:
    assert "sameness" in {m.name for m in MONITORS}


def test_finding_emitted_over_threshold(tmp_path: Path) -> None:
    """4 指標すべてが閾値を超えたとき 4 件の所見を返す。"""
    db = tmp_path / "sameness.db"
    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    now_iso = now.isoformat()
    repo = RunHistoryRepository(db_path=db)
    store = SituationStore(db_path=db)
    run_id = repo.start_run(RunRecord(started_at=now, pipeline="rss", dry_run=False))

    # 1. split_suppression: 10 件の content_dedup 抑止が別事象に割れる
    for i in range(10):
        root_id = f"root-{i}"
        dup_id = f"dup-{i}"
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id=root_id,
                title=f"Root {i}",
                url=f"https://kuebiko.example/r/{i}",
                status="posted",
                posted_channel="alert",
                discord_message_id=f"msg-r-{i}",
                created_at=now - timedelta(hours=2),
            )
        )
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id=dup_id,
                title=f"Dup {i}",
                url=f"https://kuebiko.example/d/{i}",
                status="posted",
                duplicate_of=root_id,
                failure_reason="content_dedup:jaccard",
                created_at=now - timedelta(hours=1),
            )
        )
        _seed_event(repo, f"ev-r-{i}", [root_id], now_iso)
        _seed_event(repo, f"ev-d-{i}", [dup_id], now_iso)

    # 2. double_push: 同一事象・同一 ch に 48h 内で 2 通の discord_message_id
    for j in (1, 2):
        repo.add_article(
            ArticleRecord(
                run_id=run_id,
                article_id=f"dp-{j}",
                title=f"DP {j}",
                url=f"https://kuebiko.example/dp/{j}",
                status="posted",
                posted_channel="alert",
                discord_message_id=f"msg-dp-{j}",
                created_at=now - timedelta(hours=j),
            )
        )
    _seed_event(repo, "ev-dp", ["dp-1", "dp-2"], now_iso)

    # 3. multi_situation: ev-dp が 2 つの active event 情勢に入る (1/1 = 100% > 15%)
    for s_idx in (1, 2):
        sid = f"s-evt-{s_idx}"
        store.open_situation(
            situation_id=sid,
            title=f"Event Sit {s_idx}",
            domain="cyber",
            anchors=frozenset(),
            pir_ids=(),
            kind="event",
            now_iso=now_iso,
        )
        store.record_assignment(
            situation_id=sid,
            article_id="dp-1",
            added_at=now_iso,
            assigned_by="anchor",
        )

    # 4. ml_llm_disagree: event_pair_shadow で ml_joined=1 かつ llm_same=0 が 3/5 = 60% > 40%
    with repo._connect() as conn:
        for idx, llm_same in enumerate((0, 0, 0, 1, 1)):
            conn.execute(
                "INSERT INTO event_pair_shadow"
                " (observed_at, left_id, right_id, features_json, llm_same, rule_joined, cos,"
                "  ml_proba, ml_joined)"
                " VALUES (?, ?, ?, '{}', ?, 0, 0.85, 0.9, 1)",
                (
                    (now - timedelta(hours=idx + 1)).isoformat(),
                    f"l-{idx}",
                    f"r-{idx}",
                    llm_same,
                ),
            )

    findings = run_sameness_monitor(repo, now)
    assert findings is not None
    by_key = {f.key: f for f in findings}
    assert set(by_key) == {
        "sameness.split_suppression",
        "sameness.double_push",
        "sameness.multi_situation",
        "sameness.ml_llm_disagree",
    }
    assert by_key["sameness.split_suppression"].severity == "warn"
    assert by_key["sameness.double_push"].severity == "info"
    assert by_key["sameness.multi_situation"].severity == "info"
    assert by_key["sameness.ml_llm_disagree"].severity == "info"


def test_no_findings_on_clean_db(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "clean.db")
    findings = run_sameness_monitor(repo, datetime(2026, 12, 28, tzinfo=UTC))
    assert findings == []


def test_returns_none_on_db_error(tmp_path: Path, monkeypatch: Any) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "err.db")

    def _boom() -> Any:
        raise RuntimeError("connection lost")

    monkeypatch.setattr(repo, "_connect", _boom)
    assert run_sameness_monitor(repo, datetime(2026, 12, 28, tzinfo=UTC)) is None
