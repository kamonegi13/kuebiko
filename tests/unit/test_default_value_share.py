"""IS-12 / IS-09: 分類欄の既定値割合監視 (default_value_share) の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.ops.default_value_share import (
    MIN_SAMPLE_SIZE,
    check_default_value_share,
)
from src.ops.finding_runner import MONITORS
from src.storage.run_history import RunHistoryRepository


def _seed_articles(
    repo: RunHistoryRepository,
    *,
    now: datetime,
    total: int,
    breaking: int,
    factual: int,
    intent_low: int,
) -> None:
    ts = (now - timedelta(days=1)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(total):
            atype = "breaking" if i < breaking else "analysis"
            stance = "factual_report" if i < factual else "editorial"
            conf = "low" if i < intent_low else "high"
            conn.execute(
                """
                INSERT INTO articles (
                    run_id, article_id, url, title, status, created_at,
                    article_type, editorial_stance, socio_political_intent, intent_confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    1,
                    f"art-{i}",
                    f"https://example.invalid/{i}",
                    f"Title {i}",
                    "posted",
                    ts,
                    atype,
                    stance,
                    "geopolitical",
                    conf,
                ),
            )


def _seed_run(
    repo: RunHistoryRepository,
    *,
    now: datetime,
    fetched: int,
    triage_errors: int,
) -> None:
    ts = (now - timedelta(days=1)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            """
            INSERT INTO runs (
                pipeline, started_at, status, total_fetched, triage_error_count
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("hourly-collect", ts, "completed", fetched, triage_errors),
        )


def test_registered_in_monitors() -> None:
    assert any(m.name == "default_value_share" for m in MONITORS)


def test_no_finding_below_threshold(tmp_path: Path) -> None:
    """全 4 欄がしきい値未満なら所見は空リストを返す。"""
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    repo = RunHistoryRepository(db_path=tmp_path / "db.sqlite")
    _seed_run(repo, now=now, fetched=100, triage_errors=1)
    _seed_articles(repo, now=now, total=100, breaking=69, factual=94, intent_low=59)

    findings = check_default_value_share(repo, now)
    assert findings == []


def test_finding_per_field_at_threshold(tmp_path: Path) -> None:
    """全 4 欄がしきい値以上のとき各キーの所見が severity=info で出る。"""
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    repo = RunHistoryRepository(db_path=tmp_path / "db.sqlite")
    _seed_run(repo, now=now, fetched=100, triage_errors=2)
    _seed_articles(repo, now=now, total=100, breaking=70, factual=95, intent_low=60)

    findings = check_default_value_share(repo, now)
    assert findings is not None
    keys = {f.key for f in findings}
    assert keys == {
        "content.default_value_share:article_type",
        "content.default_value_share:editorial_stance",
        "content.default_value_share:triage_fallback",
        "content.default_value_share:intent_low",
    }
    for f in findings:
        assert f.severity == "info"
        assert f.detail["denominator"] == 100
        assert "share" in f.detail


def test_none_when_sample_too_small(tmp_path: Path) -> None:
    """全欄の分母が 100 未満のときは判定保留 (None) を返す。"""
    now = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
    repo = RunHistoryRepository(db_path=tmp_path / "db.sqlite")
    _seed_run(repo, now=now, fetched=MIN_SAMPLE_SIZE - 1, triage_errors=10)
    _seed_articles(
        repo,
        now=now,
        total=MIN_SAMPLE_SIZE - 1,
        breaking=MIN_SAMPLE_SIZE - 1,
        factual=MIN_SAMPLE_SIZE - 1,
        intent_low=MIN_SAMPLE_SIZE - 1,
    )

    assert check_default_value_share(repo, now) is None
