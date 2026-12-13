"""KEV 入り後の再導出ジョブ (P1 shadow) の unit test。本番の記録は書き換えない。"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from src.cti.kev_rederive_store import fetch_recent
from src.storage.run_history import RunHistoryRepository, RunRecord
from src.ui.services import kev_rederive_job as job

NOW = datetime(2026, 12, 13, 5, 0, tzinfo=UTC)
KEV_ADDED = date(2026, 12, 11)


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    r = RunHistoryRepository(db_path=tmp_path / "rd.db")
    r.start_run(RunRecord(started_at=NOW, pipeline="t", dry_run=False))
    return r


@pytest.fixture(autouse=True)
def _kev(monkeypatch: pytest.MonkeyPatch) -> None:
    dates: dict[str, date | None] = {"CVE-2026-1": KEV_ADDED, "CVE-2020-9": date(2022, 1, 1)}
    monkeypatch.setattr("src.tools.kev_client.get_kev_added_dates", lambda: dates)
    monkeypatch.setattr("src.tools.kev_client.get_kev_cve_set", lambda: frozenset(dates))
    monkeypatch.setattr(job, "get_kev_added_dates", lambda: dates)


def _article(
    repo: RunHistoryRepository,
    aid: str,
    title: str,
    cves: list[str],
    *,
    old_sev: str | None,
    old_basis: str,
    channel: str | None = "watch",
    days_ago: float = 3.0,
) -> None:
    created = (NOW - timedelta(days=days_ago)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO articles (run_id, article_id, title, url, status, created_at,"
            " category, posted_channel) VALUES (1, ?, ?, ?, 'posted', ?, 'vulnerability', ?)",
            (aid, title, f"https://example.invalid/{aid}", created, channel),
        )
        for c in cves:
            conn.execute(
                "INSERT INTO article_entities (article_id, entity_type, value, created_at)"
                " VALUES (?, 'cve', ?, ?)",
                (aid, c, created),
            )
        conn.execute(
            "INSERT INTO article_importance_v2 (article_id, severity, severity_basis,"
            " strategic_weight, jp, nations, sir_ids, relevant, rule_version, created_at)"
            " VALUES (?, ?, ?, 'none', 'none', '', '', 0, 'old', ?)",
            (aid, old_sev, old_basis, created),
        )


def test_article_written_before_kev_listing_is_rederived_to_s3_without_touching_prod(
    repo: RunHistoryRepository,
) -> None:
    _article(
        repo,
        "a1",
        "CVE-2026-1 の重大脆弱性",
        ["CVE-2026-1"],
        old_sev="S2",
        old_basis="cvss_critical",
    )

    out = job.rederive_shadow(repo, now=NOW)

    assert out["processed"] == 1 and out["up"] == 1
    rows = fetch_recent(repo, since=NOW - timedelta(days=1))
    assert rows[0].old_severity == "S2" and rows[0].new_severity == "S3"
    assert rows[0].new_basis == "kev"
    with repo._connect() as conn:  # noqa: SLF001
        prod = conn.execute(
            "SELECT severity, severity_basis FROM article_importance_v2 WHERE article_id='a1'"
        ).fetchone()
    assert (prod["severity"], prod["severity_basis"]) == ("S2", "cvss_critical")


def test_second_run_with_unchanged_kev_state_does_nothing(repo: RunHistoryRepository) -> None:
    _article(
        repo,
        "a1",
        "CVE-2026-1 の重大脆弱性",
        ["CVE-2026-1"],
        old_sev="S2",
        old_basis="cvss_critical",
    )
    job.rederive_shadow(repo, now=NOW)
    assert job.rederive_shadow(repo, now=NOW)["processed"] == 0


def test_only_recent_kev_listings_are_candidates(repo: RunHistoryRepository) -> None:
    # 掲載が根拠窓 (90 日) より前の CVE は対象にしない。
    _article(
        repo, "old", "CVE-2020-9 の再報", ["CVE-2020-9"], old_sev="S2", old_basis="cvss_critical"
    )
    assert job.rederive_shadow(repo, now=NOW)["processed"] == 0


def test_hourly_entry_swallows_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    def boom(*_a: object, **_k: object) -> dict[str, int]:
        raise RuntimeError("db down")

    monkeypatch.setattr(job, "rederive_shadow", boom)
    assert asyncio.run(job.run_kev_rederive_shadow())["error"] == 1
