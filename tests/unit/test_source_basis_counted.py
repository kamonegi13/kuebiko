"""SOURCE_BASIS_COUNTED: 出典基盤を厳格な行だけで数える旗 (0 / shadow / 1)。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.assessment import source_basis_counted as sbc
from src.cti.source_basis import SourceBasis

_ALL = ["a1", "a2", "a3"]


def _analysis() -> Any:
    return SimpleNamespace(llm_confidence="high", leading_hypothesis="h", evidence=())


class _Store:
    def __init__(self, ids: set[str], fail: bool = False) -> None:
        self._ids = ids
        self._fail = fail

    def counted_evidence_ids(self, sid: str) -> set[str]:
        if self._fail:
            raise RuntimeError("boom")
        return self._ids


@pytest.fixture(autouse=True)
def _patch(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(repo: Any, ids: list[str], *, kev_set: Any = None) -> SourceBasis:
        # 3 件以上で high、1 件以上で medium、なければ low
        level = "high" if len(ids) >= 3 else ("medium" if ids else "low")
        return SourceBasis(len(ids), "unknown", False, confidence=level)  # type: ignore[arg-type]

    monkeypatch.setattr(sbc, "compute_source_basis", fake)


def _run(store: _Store) -> tuple[SourceBasis, Any, str]:
    return sbc.resolve_source_basis_confidence(
        repo=None,
        store=store,
        situation_id="s1",
        basis_ids=list(_ALL),
        new_aids=[],
        kev_set=None,
        analysis=_analysis(),
    )


def test_mode_defaults_to_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOURCE_BASIS_COUNTED", raising=False)
    assert sbc.source_basis_counted_mode() == "0"
    monkeypatch.setenv("SOURCE_BASIS_COUNTED", "bogus")
    assert sbc.source_basis_counted_mode() == "0"


def test_off_uses_all_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOURCE_BASIS_COUNTED", "0")
    sb, _, _ = _run(_Store({"a1"}))
    assert sb.confidence == "high"


def test_shadow_keeps_output_and_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOURCE_BASIS_COUNTED", "shadow")
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(
        sbc._log,
        "info",
        lambda ev, **kw: events.append({"event": ev, **kw}),  # noqa: SLF001
    )
    sb, conf, _ = _run(_Store({"a1"}))
    assert sb.confidence == "high"
    assert len(events) == 1
    e = events[0]
    assert e["event"] == "source_basis_counted_shadow"
    assert (e["old_basis"], e["new_basis"]) == ("high", "medium")
    assert (e["all_rows"], e["counted_rows"]) == (3, 1)
    assert e["old_confidence"] == conf
    assert e["old_confidence"] != e["new_confidence"] or e["old_basis"] != e["new_basis"]


def test_on_uses_strict_rows_plus_new(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOURCE_BASIS_COUNTED", "1")
    sb, _, _ = sbc.resolve_source_basis_confidence(
        repo=None,
        store=_Store({"a1"}),
        situation_id="s1",
        basis_ids=list(_ALL),
        new_aids=["n1"],
        kev_set=None,
        analysis=_analysis(),
    )
    assert sb.source_count == 2


def test_failure_falls_back_to_old(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOURCE_BASIS_COUNTED", "1")
    sb, _, _ = _run(_Store(set(), fail=True))
    assert sb.confidence == "high"


def test_store_counted_ids(tmp_path: Any) -> None:
    from src.assessment.situation_store import SituationStore
    from src.storage.run_history import RunHistoryRepository

    db = tmp_path / "t.db"
    RunHistoryRepository(db_path=db)
    store = SituationStore(db_path=db)
    row = store.open_situation(
        title="t", domain="d", anchors=frozenset(), pir_ids=(), now_iso="2026-11-28T00:00:00+00:00"
    )
    sid = row.situation_id
    for aid, pol, assessed, weak in [
        ("ok", "supports", True, False),
        ("neu", "neutral", True, False),
        ("unass", "supports", False, False),
        ("weak", "supports", True, True),
    ]:
        store.record_assignment(
            situation_id=sid,
            article_id=aid,
            added_at="2026-11-28T00:00:00+00:00",
            assigned_by="seed",
        )
        with store._repo._connect() as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE situation_evidence SET polarity=?, assessed_at=?, weak_at=?"
                " WHERE situation_id=? AND article_id=?",
                (pol, "x" if assessed else None, "x" if weak else None, sid, aid),
            )
    assert store.counted_evidence_ids(sid) == {"ok"}
