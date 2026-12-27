"""scripts/correct_situation_claim.py (訂正 1) のテスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from scripts.correct_situation_claim import main
from src.assessment.situation_store import RevisionRow, SituationStore


def _seed_situation(
    store: SituationStore, *, kind: str = "event", situation_id: str | None = None
) -> tuple[str, int]:
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC).isoformat()
    sit = store.open_situation(
        title="元の結論文 (成功したとする記述)",
        domain="cyber",
        anchors=frozenset({"cve:CVE-2026-9999"}),
        pir_ids=(),
        now_iso=now,
        kind="standing" if kind == "standing" else "event",
        situation_id=situation_id,
    )
    rev = store.add_revision(
        RevisionRow(
            situation_id=sit.situation_id,
            rev=0,
            claim="元の結論文 (成功したとする記述)",
            claim_type="assessment",
            leading_hypothesis="H1",
            confidence="moderate",
            confidence_basis="basis",
            hypotheses_json="[]",
            assumptions_json="[]",
            missing_json="[]",
            indicators_json="[]",
            implication="imp",
            delta_type="escalated",
            delta_note="initial",
            created_at=now,
            run_id="run-1",
        )
    )
    return sit.situation_id, rev.rev


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    db = tmp_path / "test.db"
    store = SituationStore(db_path=db)
    sid, rev = _seed_situation(store)
    claim_file = tmp_path / "claim.txt"
    claim_file.write_text("訂正後の結論文 (試みに留まるとする記述)\n", encoding="utf-8")

    rc = main(
        [
            "--situation-id",
            sid,
            "--claim-file",
            str(claim_file),
            "--expected-rev",
            str(rev),
            "--reason",
            "出典の記述に合わせて、試みと成功を区別",
            "--db-path",
            str(db),
        ]
    )
    assert rc == 0
    latest = store.latest_revision(sid)
    assert latest is not None
    assert latest.rev == rev
    assert latest.claim == "元の結論文 (成功したとする記述)"


def test_stale_expected_rev_is_rejected(tmp_path: Path) -> None:
    db = tmp_path / "test.db"
    store = SituationStore(db_path=db)
    sid, rev = _seed_situation(store)
    claim_file = tmp_path / "claim.txt"
    claim_file.write_text("訂正後の結論文\n", encoding="utf-8")

    rc = main(
        [
            "--situation-id",
            sid,
            "--claim-file",
            str(claim_file),
            "--expected-rev",
            str(rev + 99),
            "--reason",
            "テスト",
            "--apply",
            "--db-path",
            str(db),
        ]
    )
    assert rc == 2
    latest = store.latest_revision(sid)
    assert latest is not None
    assert latest.rev == rev


def test_correction_appends_revision_and_updates_title(tmp_path: Path) -> None:
    db = tmp_path / "test.db"
    store = SituationStore(db_path=db)
    sid, rev = _seed_situation(store, kind="event", situation_id="s-ev-1")
    standing_id, standing_rev = _seed_situation(store, kind="standing", situation_id="s-st-1")

    claim_file = tmp_path / "claim.txt"
    new_text = "訂正後の結論文 (試みに留まるとする記述)"
    claim_file.write_text(new_text + "\n", encoding="utf-8")

    rc = main(
        [
            "--situation-id",
            sid,
            "--claim-file",
            str(claim_file),
            "--expected-rev",
            str(rev),
            "--reason",
            "出典の記述に合わせて、試みと成功を区別",
            "--apply",
            "--db-path",
            str(db),
        ]
    )
    assert rc == 0
    latest = store.latest_revision(sid)
    assert latest is not None
    assert latest.rev == rev + 1
    assert latest.claim == new_text
    assert latest.delta_type == "claim_revised"
    assert latest.delta_note == "訂正: 出典の記述に合わせて、試みと成功を区別"
    assert latest.run_id == "manual-correction"

    sit = store.get_situation(sid)
    assert sit is not None
    assert sit.title == new_text

    # standing 情勢は title を追従更新しない (title_follows_claim が False)
    rc2 = main(
        [
            "--situation-id",
            standing_id,
            "--claim-file",
            str(claim_file),
            "--expected-rev",
            str(standing_rev),
            "--reason",
            "出典に合わせて修正",
            "--apply",
            "--db-path",
            str(db),
        ]
    )
    assert rc2 == 0
    standing = store.get_situation(standing_id)
    assert standing is not None
    assert standing.title == "元の結論文 (成功したとする記述)"
