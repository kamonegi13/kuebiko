"""台帳の「数える根拠」の厳格な定義。

厳格な行 = 非 weak ∧ 評価済み ∧ supports/contradicts。確度の上限 (日本の直接の根拠) は厳格な行だけで
判定し、カードは「評価に使った根拠 (厳格) / 割り当てた記事 (非 weak 全行)」の両方を出す。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.assessment.counted_evidence import assigned_evidence_clause, counted_evidence_clause
from src.assessment.situation_store import SituationStore
from src.assessment.standing import ensure_standing_situations, has_jp_direct_evidence
from src.assessment.standing_proximity import count_proximity
from src.storage.run_history import RunHistoryRepository

_NOW = datetime(2026, 11, 28, 6, 0, tzinfo=UTC)
_NOW_ISO = _NOW.isoformat()
_SID = "s-standing-prepos-cn"
_SINCE = "2026-10-29T00:00:00+00:00"


@pytest.fixture
def store(tmp_path: Path) -> SituationStore:
    db = tmp_path / "counted.db"
    RunHistoryRepository(db_path=db)
    store = SituationStore(db_path=db)
    ensure_standing_situations(store=store, now_iso=_NOW_ISO)
    return store


def _add(
    store: SituationStore,
    aid: str,
    country: str | None,
    *,
    polarity: str = "neutral",
    assessed: bool = False,
    weak: bool = False,
) -> None:
    with store._repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO runs (started_at, pipeline, dry_run, status) VALUES (?, 't', 0, 'done')",
            (_NOW_ISO,),
        )
        rid = conn.execute("SELECT MAX(id) FROM runs").fetchone()[0]
        conn.execute(
            "INSERT INTO articles (run_id, article_id, title, url, status, created_at,"
            " victim_country_iso) VALUES (?,?,?,?, 'posted', ?, ?)",
            (rid, aid, f"t-{aid}", f"https://x/{aid}", _NOW_ISO, country),
        )
    store.record_assignment(
        situation_id=_SID, article_id=aid, added_at=_NOW_ISO, assigned_by="standing"
    )
    with store._repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "UPDATE situation_evidence SET polarity=?, assessed_at=?, weak_at=?"
            " WHERE situation_id=? AND article_id=?",
            (polarity, _NOW_ISO if assessed else None, _NOW_ISO if weak else None, _SID, aid),
        )


class TestClauseAndMode:
    def test_clause_uses_alias(self) -> None:
        clause = counted_evidence_clause("e")
        assert "e.weak_at IS NULL" in clause
        assert "e.assessed_at IS NOT NULL" in clause
        assert "e.polarity IN ('supports', 'contradicts')" in clause

    def test_clause_without_alias(self) -> None:
        assert counted_evidence_clause().startswith("weak_at IS NULL")

    def test_assigned_clause_is_not_weak_only(self) -> None:
        assert assigned_evidence_clause("e") == "e.weak_at IS NULL"
        assert assigned_evidence_clause() == "weak_at IS NULL"


class TestHasJpDirectEvidence:
    def test_neutral_unassessed_jp_row_does_not_lift_cap(self, store: SituationStore) -> None:
        _add(store, "jp-neutral", "JP")
        _add(store, "jp-neutral-assessed", "JP", polarity="neutral", assessed=True)
        assert has_jp_direct_evidence(db_path=store._repo.db_path, situation_id=_SID) is False  # noqa: SLF001

    def test_assessed_supporting_jp_row_counts(self, store: SituationStore) -> None:
        _add(store, "jp-ok", "JP", polarity="supports", assessed=True)
        assert has_jp_direct_evidence(db_path=store._repo.db_path, situation_id=_SID) is True  # noqa: SLF001

    def test_weak_row_is_ignored(self, store: SituationStore) -> None:
        _add(store, "jp-weak", "JP", polarity="supports", assessed=True, weak=True)
        assert has_jp_direct_evidence(db_path=store._repo.db_path, situation_id=_SID) is False  # noqa: SLF001


class TestCountProximityStrict:
    def test_strict_excludes_neutral_unassessed_and_weak(self, store: SituationStore) -> None:
        _add(store, "ok1", "JP", polarity="supports", assessed=True)
        _add(store, "ok2", "PL", polarity="contradicts", assessed=True)
        _add(store, "neu", "JP", polarity="neutral", assessed=True)
        _add(store, "una", "JP")
        _add(store, "wk", "JP", polarity="supports", assessed=True, weak=True)
        with store._repo._connect() as conn:  # noqa: SLF001
            legacy = count_proximity(conn, _SID, since_iso=_SINCE)
            strict = count_proximity(conn, _SID, since_iso=_SINCE, counted=True)
        assert legacy == {"direct": 4, "indirect": 1, "unknown": 0}
        assert strict == {"direct": 1, "indirect": 1, "unknown": 0}


class TestPostureCardCounts:
    def test_card_shows_counted_and_assigned_separately(self, store: SituationStore) -> None:
        from src.ui.services.standing_posture import build_standing_posture

        _add(store, "ok", "JP", polarity="supports", assessed=True)
        _add(store, "neu", "JP", polarity="neutral", assessed=True)
        _add(store, "una", "PL")
        _add(store, "wk", "JP", polarity="supports", assessed=True, weak=True)
        card = next(
            c
            for c in build_standing_posture(db_path=store._repo.db_path, now=_NOW)  # noqa: SLF001
            if c["situation_id"] == _SID
        )
        # 旧フィールドは互換のため全行 (weak 込み) のまま
        assert (card["evidence_related_30d"], card["evidence_direct_30d"]) == (4, 3)
        assert card["evidence_proximity_30d"] == {"direct": 3, "indirect": 1, "unknown": 0}
        # 新フィールド: N = 厳格 / M = 非 weak の全行
        assert (card["evidence_counted_30d"], card["evidence_counted_direct_30d"]) == (1, 1)
        assert (card["evidence_assigned_30d"], card["evidence_assigned_direct_30d"]) == (3, 2)
        assert card["evidence_proximity_counted_30d"] == {
            "direct": 1,
            "indirect": 0,
            "unknown": 0,
        }


class TestRegistration:
    def test_flag_and_shadow_event_are_gone(self) -> None:
        from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST

        assert "ledger_counted_evidence_shadow" not in SHADOW_EVENT_ALLOWLIST
