"""台帳の「数える根拠」の厳格な定義 (LEDGER_COUNTED_EVIDENCE、2026-11-28)。

厳格な行 = 非 weak ∧ 評価済み ∧ supports/contradicts。常設の問いの確度の上限 (日本の直接の根拠)・
カードの件数・近さの内訳が、neutral・未評価・weak の行を数えない。0 = 従来 / shadow = 両方を計算して
ログだけ / 1 = 厳格。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from src.assessment.counted_evidence import (
    COUNTED_EVIDENCE_EVENT,
    counted_evidence_clause,
    counted_evidence_mode,
    resolve_counted,
)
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

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [(None, "0"), ("0", "0"), ("shadow", "shadow"), ("1", "1"), (" 1 ", "1"), ("x", "0")],
    )
    def test_mode_parsing(
        self, monkeypatch: pytest.MonkeyPatch, raw: str | None, expected: str
    ) -> None:
        if raw is None:
            monkeypatch.delenv("LEDGER_COUNTED_EVIDENCE", raising=False)
        else:
            monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", raw)
        assert counted_evidence_mode() == expected


class TestResolve:
    def test_mode_0_uses_legacy_and_computes_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "0")
        calls: list[bool] = []

        def compute(strict: bool) -> int:
            calls.append(strict)
            return 10 if not strict else 2

        assert resolve_counted("site", "s1", compute, lambda v: {"n": v}) == 10
        assert calls == [False]

    def test_shadow_returns_legacy_and_logs_both(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "shadow")
        with capture_logs() as logs:
            got = resolve_counted(
                "site", "s1", lambda strict: 2 if strict else 10, lambda v: {"n": v}
            )
        assert got == 10
        ev = [r for r in logs if r["event"] == COUNTED_EVIDENCE_EVENT]
        assert len(ev) == 1
        assert ev[0]["site"] == "site"
        assert ev[0]["situation_id"] == "s1"
        assert ev[0]["before"] == {"n": 10}
        assert ev[0]["after"] == {"n": 2}
        assert ev[0]["changed"] is True

    def test_shadow_survives_strict_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "shadow")

        def compute(strict: bool) -> int:
            if strict:
                raise RuntimeError("boom")
            return 5

        assert resolve_counted("site", "s1", compute, lambda v: {"n": v}) == 5

    def test_mode_1_uses_strict(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "1")
        assert resolve_counted("s", "s1", lambda strict: 2 if strict else 10, lambda v: {}) == 2


class TestHasJpDirectEvidence:
    def test_neutral_unassessed_jp_row_counts_only_in_legacy(
        self, store: SituationStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _add(store, "jp-neutral", "JP")
        db = store._repo.db_path  # noqa: SLF001
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "0")
        assert has_jp_direct_evidence(db_path=db, situation_id=_SID) is True
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "1")
        assert has_jp_direct_evidence(db_path=db, situation_id=_SID) is False

    def test_assessed_supporting_jp_row_counts_in_strict(
        self, store: SituationStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _add(store, "jp-ok", "JP", polarity="supports", assessed=True)
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "1")
        assert has_jp_direct_evidence(db_path=store._repo.db_path, situation_id=_SID) is True  # noqa: SLF001

    def test_weak_row_is_ignored_in_strict(
        self, store: SituationStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _add(store, "jp-weak", "JP", polarity="supports", assessed=True, weak=True)
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "1")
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
    def test_card_counts_follow_flag(
        self, store: SituationStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.ui.services.standing_posture import build_standing_posture

        _add(store, "ok", "JP", polarity="supports", assessed=True)
        _add(store, "neu", "JP", polarity="neutral", assessed=True)
        _add(store, "una", "PL")
        db = store._repo.db_path  # noqa: SLF001

        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "0")
        card0 = next(
            c for c in build_standing_posture(db_path=db, now=_NOW) if c["situation_id"] == _SID
        )
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "1")
        card1 = next(
            c for c in build_standing_posture(db_path=db, now=_NOW) if c["situation_id"] == _SID
        )
        assert (card0["evidence_related_30d"], card0["evidence_direct_30d"]) == (3, 2)
        assert (card1["evidence_related_30d"], card1["evidence_direct_30d"]) == (1, 1)
        assert card1["evidence_proximity_30d"] == {"direct": 1, "indirect": 0, "unknown": 0}

    def test_shadow_keeps_legacy_values_and_logs(
        self, store: SituationStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.ui.services.standing_posture import build_standing_posture

        _add(store, "ok", "JP", polarity="supports", assessed=True)
        _add(store, "una", "PL")
        monkeypatch.setenv("LEDGER_COUNTED_EVIDENCE", "shadow")
        with capture_logs() as logs:
            card = next(
                c
                for c in build_standing_posture(db_path=store._repo.db_path, now=_NOW)  # noqa: SLF001
                if c["situation_id"] == _SID
            )
        assert card["evidence_related_30d"] == 2
        sites = {r["site"] for r in logs if r["event"] == COUNTED_EVIDENCE_EVENT}
        assert {"posture_counts", "posture_proximity"} <= sites


class TestRegistration:
    def test_event_is_in_shadow_allowlist(self) -> None:
        from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST

        assert COUNTED_EVIDENCE_EVENT in SHADOW_EVENT_ALLOWLIST
