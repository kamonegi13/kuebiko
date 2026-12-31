"""Phase 1-06a: 訂正伝播 (correction_propagation) 単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.eventnews.correction_propagation import propagate_event_correction
from src.storage.run_history import RunHistoryRepository


def test_propagate_invalidates_versions_and_resets_situation_evidence(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "corr.db")
    now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
    now_iso = now.isoformat()

    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_items ("
            "  id, origin, status, change_kind, current_version, importance,"
            "  best_source_tier, independent_sources, state_media_count,"
            "  unclassified_sources, first_reported_at, last_reported_at,"
            "  created_at, updated_at"
            ") VALUES ('ev1', 'live', 'active', 'new', 2, 'high', 'major', 2, 0, 0, ?, ?, ?, ?)",
            (now_iso, now_iso, now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO event_item_members ("
            "  item_id, article_id, joined_at, contributed_new_facts, join_signal"
            ") VALUES ('ev1', 'art1', ?, 1, 'seed')",
            (now_iso,),
        )
        conn.execute(
            "INSERT INTO event_item_versions ("
            "  item_id, version, generated_at, model, prompt_version,"
            "  headline, body_json, new_facts_json"
            ") VALUES ('ev1', 2, ?, 'm', 'v1', 'H', '{}', '[]')",
            (now_iso,),
        )
        conn.execute(
            "INSERT INTO situation_evidence ("
            "  situation_id, article_id, polarity, attribution_basis,"
            "  excerpt, source_tier, added_at, assessed_at"
            ") VALUES ('sit1', 'art1', 'support', 'explicit', 'ex', 'major', ?, ?)",
            (now_iso, now_iso),
        )

    res = propagate_event_correction(repo, item_ids=["ev1"], reason="undo_merge", now=now)
    assert res.invalidated_versions == 1
    assert res.reset_event_items == 1
    assert res.reset_evidence_rows == 1

    with repo._connect() as conn:  # noqa: SLF001
        ver = conn.execute(
            "SELECT invalidated_at FROM event_item_versions WHERE item_id='ev1' AND version=2"
        ).fetchone()
        ev = conn.execute("SELECT current_version FROM event_items WHERE id='ev1'").fetchone()
        se = conn.execute(
            "SELECT assessed_at FROM situation_evidence "
            "WHERE situation_id='sit1' AND article_id='art1'"
        ).fetchone()
    assert ver["invalidated_at"] == now_iso
    assert ev["current_version"] == 0
    assert se["assessed_at"] is None

    # 冪等性: 再実行しても更新件数 0
    res2 = propagate_event_correction(repo, item_ids=["ev1"], reason="undo_merge", now=now)
    assert res2.invalidated_versions == 0
    assert res2.reset_event_items == 0
    assert res2.reset_evidence_rows == 0
