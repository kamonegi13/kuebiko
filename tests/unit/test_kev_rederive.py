"""KEV 入り後の深刻度の再導出 (P1 shadow) の unit test。

本番の ``article_importance_v2`` は書き換えず、別の表に「再導出すると何が変わるか」だけを残す。
事前登録: docs/replay_prereg/vuln_notability_1213.md §8.3。
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from src.cti.kev_rederive import (
    Rederived,
    change_kind,
    state_sig,
    summarize,
)
from src.cti.kev_rederive_store import fetch_recent, processed_sigs, record
from src.storage.run_history import RunHistoryRepository

NOW = datetime(2026, 12, 13, 5, 0, tzinfo=UTC)


def test_state_sig_is_stable_and_changes_with_kev_state() -> None:
    a = state_sig({"CVE-1": date(2026, 12, 1), "CVE-2": None})
    assert a == state_sig({"CVE-2": None, "CVE-1": date(2026, 12, 1)})
    assert a != state_sig({"CVE-1": date(2026, 12, 1)})
    assert a != state_sig({"CVE-1": date(2026, 12, 2), "CVE-2": None})


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (None, "S3", "up"),
        ("S1", "S3", "up"),
        ("S2", "S2", "same"),
        ("S3", "S2", "down"),
        ("S3", None, "down"),
        (None, None, "same"),
    ],
)
def test_change_kind(old: str | None, new: str | None, expected: str) -> None:
    assert change_kind(old, new) == expected


def _row(
    aid: str,
    *,
    old: str | None,
    new: str | None,
    relevant: bool = True,
    channel: str | None = None,
) -> Rederived:
    return Rederived(
        article_id=aid,
        state_sig="x",
        old_severity=old,
        old_basis="cvss_critical",
        new_severity=new,
        new_basis="kev" if new == "S3" else "cvss_critical",
        new_relevant=relevant,
        posted_channel=channel,
    )


def test_summarize_counts_upgrades_and_unalerted_candidates() -> None:
    rows = [
        _row("a", old="S2", new="S3", channel="watch"),  # 上がり・関連あり・alert なし → 見逃し候補
        _row("b", old=None, new="S3", relevant=False, channel="watch"),  # 上がり・関連なし
        _row("c", old="S1", new="S3", channel="alert"),  # 上がり・既に alert
        _row("d", old="S3", new="S3", channel="vuln"),  # 変化なし
        _row("e", old="S3", new="S2"),  # 下がり
    ]
    s = summarize(rows)
    assert (s.n, s.up, s.same, s.down) == (5, 3, 1, 1)
    assert s.up_unalerted_relevant == 1


# ---------- store ----------


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "rd.db")


def test_record_fetch_and_processed_sigs_roundtrip(repo: RunHistoryRepository) -> None:
    record(repo, [_row("a", old="S2", new="S3")], rederived_at=NOW)
    rows = fetch_recent(repo, since=NOW - timedelta(days=1))
    assert [r.article_id for r in rows] == ["a"] and rows[0].new_severity == "S3"
    assert processed_sigs(repo, ["a", "z"]) == {"a": {"x"}}


def test_record_same_article_and_state_is_idempotent(repo: RunHistoryRepository) -> None:
    record(repo, [_row("a", old="S2", new="S3")], rederived_at=NOW)
    record(repo, [_row("a", old="S2", new="S3")], rederived_at=NOW + timedelta(hours=1))
    assert len(fetch_recent(repo, since=NOW - timedelta(days=1))) == 1
