"""出力上限で途中で切れた状況総括の判定 (2026-11-28、11-19 監査 D1 P0-2a の履歴の扱い)。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.storage.run_history import RunHistoryRepository, StatusSynthesisRecord
from src.synthesis.truncation import TRUNCATED_NOTE, is_synthesis_truncated, truncation_fields
from src.ui.services.retrospect import build_retrospect

_T0 = datetime(2026, 6, 1, tzinfo=UTC)


def _rec(
    weight_section: str = "w",
    chain_section: str = "c",
    cog_section: str = "g",
    spillover_section: str = "s",
    pir_section: str = "p",
) -> StatusSynthesisRecord:
    return StatusSynthesisRecord(
        period_type="weekly",
        period_start=_T0,
        period_end=_T0,
        headline="h",
        axes_evidence="{}",
        weight_section=weight_section,
        chain_section=chain_section,
        cog_section=cog_section,
        spillover_section=spillover_section,
        pir_section=pir_section,
    )


def test_complete_record_is_not_truncated() -> None:
    assert is_synthesis_truncated(_rec()) is False


def test_later_sections_all_empty_is_truncated() -> None:
    rec = _rec(chain_section="", cog_section="", spillover_section="", pir_section="")
    assert is_synthesis_truncated(rec) is True


def test_chain_present_but_cog_spillover_pir_empty_is_truncated() -> None:
    # 日次 id 438 型: 比重 6000 字・連鎖あり・以降が空
    assert is_synthesis_truncated(_rec(cog_section="", spillover_section="", pir_section=""))


def test_single_empty_section_is_not_truncated() -> None:
    assert is_synthesis_truncated(_rec(pir_section="")) is False
    assert is_synthesis_truncated(_rec(spillover_section="  ")) is False


def test_empty_weight_is_not_truncated() -> None:
    rec = _rec(weight_section="", cog_section="", spillover_section="", pir_section="")
    assert is_synthesis_truncated(rec) is False


def test_truncation_fields_carry_note_only_when_truncated() -> None:
    assert truncation_fields(_rec()) == {"truncated": False}
    cut = _rec(cog_section="", spillover_section="", pir_section="")
    assert truncation_fields(cut) == {"truncated": True, "truncated_note": TRUNCATED_NOTE}
    assert "途中で切れています" in TRUNCATED_NOTE


def test_retrospect_marks_truncated_week(tmp_path: Path) -> None:
    from src.ui.services.retrospect import _week_window

    repo = RunHistoryRepository(db_path=tmp_path / "t.db")
    now = datetime(2026, 6, 10, 12, 0, tzinfo=UTC)
    start, end, _ = _week_window(1, now)
    repo.upsert_status_synthesis(
        StatusSynthesisRecord(
            period_type="weekly",
            period_start=start,
            period_end=end,
            headline="h",
            weight_section="w" * 6000,
            chain_section="",
            cog_section="",
            spillover_section="",
            pir_section="",
            axes_evidence="{}",
        )
    )
    snap = build_retrospect(repo, weeks_ago=1, now=now)
    assert snap["synthesis"]["truncated"] is True
    assert snap["synthesis"]["truncated_note"] == TRUNCATED_NOTE
