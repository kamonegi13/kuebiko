"""KEV 入り後の再導出ジョブ (P1 / P4-01b 本番 S3 昇格) の unit test。"""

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
    category: str = "vulnerability",
    summary: str = "",
    exploitation: str | None = None,
    channel: str | None = "watch",
    days_ago: float = 3.0,
) -> None:
    created = (NOW - timedelta(days=days_ago)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO articles (run_id, article_id, title, summary, url, status, created_at,"
            " category, posted_channel) VALUES (1, ?, ?, ?, ?, 'posted', ?, ?, ?)",
            (aid, title, summary, f"https://example.invalid/{aid}", created, category, channel),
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
        if exploitation is not None:
            conn.execute(
                "INSERT INTO article_severity_axes (article_id, scope, impact, confirmation,"
                " magnitude, exploitation, actor, target, model, created_at)"
                " VALUES (?, 'single_org', 'data_exposure', 'confirmed', 'unknown',"
                " ?, 'unknown', 'general', 'test', ?)",
                (aid, exploitation, created),
            )


def test_vuln_article_written_before_kev_listing_is_promoted_to_s3(
    repo: RunHistoryRepository,
) -> None:
    """P4-01b: 脆弱性カテゴリの KEV 昇格は shadow 記録と同時に article_importance_v2 を S3 更新。"""
    _article(
        repo,
        "a1",
        "CVE-2026-1 の重大脆弱性",
        ["CVE-2026-1"],
        old_sev="S2",
        old_basis="cvss_critical",
    )

    out = job.rederive_shadow(repo, now=NOW)

    assert out["processed"] == 1 and out["up"] == 1 and out["promoted"] == 1
    rows = fetch_recent(repo, since=NOW - timedelta(days=1))
    assert rows[0].old_severity == "S2" and rows[0].new_severity == "S3"
    assert rows[0].new_basis == "kev"
    with repo._connect() as conn:  # noqa: SLF001
        prod = conn.execute(
            "SELECT severity, severity_basis FROM article_importance_v2 WHERE article_id='a1'"
        ).fetchone()
    assert (prod["severity"], prod["severity_basis"]) == ("S3", "kev")


def test_incidental_cve_mention_without_exploitation_is_not_promoted(
    repo: RunHistoryRepository,
) -> None:
    """P4-01b 回帰 (#9 型): 侵害事案で未確認の傍論 CVE 言及は shadow 記録のみで本番未更新。"""
    _article(
        repo,
        "a_incidental",
        "恐喝グループが医療ベンダー侵害を主張",
        ["CVE-2026-1"],
        old_sev="S1",
        old_basis="incident",
        category="breach",
        summary="本文末尾で参考として CVE-2026-1 に触れるが関連未確認。",
        exploitation="not_applicable",
    )

    out = job.rederive_shadow(repo, now=NOW)

    assert out["processed"] == 1 and out["promoted"] == 0
    with repo._connect() as conn:  # noqa: SLF001
        prod = conn.execute(
            "SELECT severity, severity_basis FROM article_importance_v2"
            " WHERE article_id='a_incidental'"
        ).fetchone()
    assert (prod["severity"], prod["severity_basis"]) == ("S1", "incident")


def test_active_exploitation_breach_with_summary_cve_is_promoted(
    repo: RunHistoryRepository,
) -> None:
    """P4-01b 回帰 (#29/#33/#39 型): 実悪用確認済の侵害記事で要約に KEV CVE があれば S3 昇格。"""
    _article(
        repo,
        "a_breach_kev",
        "クラウド侵害を公表、認証情報のローテーションを呼びかけ",
        ["CVE-2026-1"],
        old_sev="S2",
        old_basis="harm",
        category="breach",
        summary="攻撃者は CVE-2026-1 を悪用してクラウドサーバへ侵入した。",
        exploitation="exploited_in_wild",
    )

    out = job.rederive_shadow(repo, now=NOW)

    assert out["processed"] == 1 and out["promoted"] == 1
    with repo._connect() as conn:  # noqa: SLF001
        prod = conn.execute(
            "SELECT severity, severity_basis FROM article_importance_v2"
            " WHERE article_id='a_breach_kev'"
        ).fetchone()
    assert prod["severity"] == "S3"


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
    out2 = job.rederive_shadow(repo, now=NOW)
    assert out2["processed"] == 0 and out2["promoted"] == 0


def test_only_recent_kev_listings_are_candidates(repo: RunHistoryRepository) -> None:
    # 掲載が根拠窓 (90 日) より前の CVE は対象にしない。
    _article(
        repo, "old", "CVE-2020-9 の再報", ["CVE-2020-9"], old_sev="S2", old_basis="cvss_critical"
    )
    out = job.rederive_shadow(repo, now=NOW)
    assert out["processed"] == 0 and out["promoted"] == 0


def test_hourly_entry_swallows_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    def boom(*_a: object, **_k: object) -> dict[str, int]:
        raise RuntimeError("db down")

    monkeypatch.setattr(job, "rederive_shadow", boom)
    assert asyncio.run(job.run_kev_rederive_shadow())["error"] == 1
