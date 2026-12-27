"""古くなった版の作り直しの規則 (EVENTNEWS_STALE_REGEN、2026-11-28 監査 P5)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import structlog

from src.eventnews import stale_regen as sr
from src.eventnews.stale_regen import StaleRow
from src.storage.run_history import RunHistoryRepository
from src.ui.services import eventnews_stale_regen as svc

_NOW = datetime(2026, 11, 28, 3, 0, tzinfo=UTC)


def _row(
    item_id: str = "ev-1",
    *,
    n_after: int = 0,
    alert_after: bool = False,
    alert_before: bool = False,
    last: str = "2026-11-27T00:00:00+00:00",
) -> StaleRow:
    return StaleRow(
        item_id=item_id,
        version_generated_at="2026-11-26T00:00:00+00:00",
        n_members=10,
        n_after=n_after,
        alert_after=alert_after,
        alert_before=alert_before,
        last_reported_at=last,
    )


class TestRule:
    def test_fresh_version_is_not_stale(self) -> None:
        assert sr.stale_reasons(_row(n_after=2)) == ()

    def test_new_members_threshold(self) -> None:
        assert sr.stale_reasons(_row(n_after=3)) == ("new_members",)
        assert sr.stale_reasons(_row(n_after=2), min_new=2) == ("new_members",)

    def test_alert_joined_only_when_version_had_no_alert(self) -> None:
        assert sr.stale_reasons(_row(n_after=1, alert_after=True)) == ("alert_joined",)
        assert sr.stale_reasons(_row(n_after=1, alert_after=True, alert_before=True)) == ()

    def test_rank_puts_alert_first_then_more_new_then_recent(self) -> None:
        rows = [
            _row("a", n_after=3, last="2026-11-27T00:00:00+00:00"),
            _row("b", n_after=5, last="2026-11-20T00:00:00+00:00"),
            _row("c", n_after=1, alert_after=True),
            _row("d", n_after=3, last="2026-11-28T00:00:00+00:00"),
            _row("e", n_after=0),
        ]
        ranked = [r.item_id for r, _ in sr.rank_stale(rows, min_new=3)]
        assert ranked == ["c", "b", "d", "a"]

    @pytest.mark.parametrize(("raw", "expect"), [("", 3), ("x", 3), ("0", 3), ("5", 5)])
    def test_min_new_env(self, monkeypatch: pytest.MonkeyPatch, raw: str, expect: int) -> None:
        monkeypatch.setenv(sr.MIN_NEW_ENV, raw)
        assert sr.min_new_members() == expect

    @pytest.mark.parametrize(
        ("raw", "expect"), [("", "shadow"), ("0", "0"), ("bogus", "0"), ("shadow", "shadow")]
    )
    def test_mode(self, monkeypatch: pytest.MonkeyPatch, raw: str, expect: str) -> None:
        monkeypatch.setenv(sr.MODE_ENV, raw)
        assert sr.mode() == expect


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "stale.db")


def _seed(repo: RunHistoryRepository) -> None:
    """ev-old: 版の後に 3 件参加 / ev-alert: 版の後に alert の 1 件 / ev-new: 版が新しい。"""
    gen_at = _NOW - timedelta(days=2)
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO runs (started_at, pipeline, dry_run, status) VALUES (?, 't', 0, 'done')",
            (_NOW.isoformat(),),
        )
        rid = conn.execute("SELECT MAX(id) FROM runs").fetchone()[0]

    def art(aid: str, channel: str | None) -> None:
        with repo._connect() as conn:  # noqa: SLF001
            conn.execute(
                "INSERT INTO articles (run_id, article_id, title, url, status, created_at,"
                " posted_channel) VALUES (?,?,?,?, 'posted', ?, ?)",
                (rid, aid, aid, f"https://kuebiko.example/{aid}", _NOW.isoformat(), channel),
            )

    for item_id, before, after, alert_after in (
        ("ev-old", 2, 3, False),
        ("ev-alert", 2, 1, True),
        ("ev-new", 4, 0, False),
    ):
        repo.create_event_item(
            item_id=item_id,
            origin="live",
            first_reported_at=_NOW - timedelta(days=3),
            last_reported_at=_NOW - timedelta(hours=1),
            importance="medium",
            when=_NOW,
        )
        for i in range(before + after):
            aid = f"{item_id}-a{i}"
            joined = gen_at - timedelta(hours=1) if i < before else gen_at + timedelta(hours=i)
            art(aid, "alert" if (alert_after and i >= before) else "watch")
            repo.add_event_member(
                item_id=item_id,
                article_id=aid,
                joined_at=joined,
                contributed_new_facts=0,
                join_signal="",
            )
        repo.record_event_version(
            item_id=item_id,
            version=1,
            generated_at=gen_at,
            model="m",
            prompt_version="v",
            headline="h",
            body_json="{}",
            new_facts_json="[]",
            verified_at=None,
            dropped_lines=0,
            repaired_ids=0,
        )
        repo.update_event_item(item_id, {"current_version": 1})


def test_repo_rows_count_members_after_version(repo: RunHistoryRepository) -> None:
    _seed(repo)
    rows = {r.item_id: r for r in repo.stale_event_rows(active_since=_NOW - timedelta(days=7))}
    assert (rows["ev-old"].n_members, rows["ev-old"].n_after) == (5, 3)
    assert rows["ev-alert"].alert_after and not rows["ev-alert"].alert_before
    assert rows["ev-new"].n_after == 0
    assert repo.stale_event_rows(active_since=_NOW) == []  # 最終報道が窓より古い


async def test_service_shadow_logs_without_generating(
    repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(repo)
    monkeypatch.setenv(sr.MODE_ENV, "shadow")
    monkeypatch.setattr(svc, "datetime", _FrozenDatetime)
    with structlog.testing.capture_logs() as logs:
        out = await svc.run_stale_regen(repo)
    assert out == {
        "mode": "shadow",
        "candidates": 2,
        "reasons": {"alert_joined": 1, "new_members": 1},
    }
    shadow = [e for e in logs if e["event"] == "eventnews_stale_regen_shadow"]
    assert shadow and shadow[0]["item_ids"] == ["ev-alert", "ev-old"]
    rec = repo.get_event_item("ev-old")
    assert rec is not None and rec.state.current_version == 1  # 版は進まない


async def test_service_off_does_nothing(
    repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(sr.MODE_ENV, "0")
    assert await svc.run_stale_regen(repo) == {"mode": "0"}


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz: object = None) -> _FrozenDatetime:
        return cls.fromtimestamp(_NOW.timestamp(), tz=UTC)


async def test_service_on_regenerates_top_candidates_within_cap(
    repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.eventnews import runner
    from src.eventnews.runner import BackfillStats

    _seed(repo)
    monkeypatch.setenv(sr.MODE_ENV, "1")
    monkeypatch.setenv(sr.PER_RUN_ENV, "1")
    monkeypatch.setattr(svc, "datetime", _FrozenDatetime)
    monkeypatch.setattr(svc, "load_app_config", lambda: object())
    monkeypatch.setattr(svc, "_hydrate", lambda _repo, ids: [(i, []) for i in ids])
    seen: list[object] = []

    async def fake_generate_pending(
        _repo: object, pending: list[object], _factory: object, **_: object
    ) -> BackfillStats:
        seen.extend(pending)
        return BackfillStats(attempted=1, generated=1, skipped=0, failed=0)

    monkeypatch.setattr(runner, "generate_pending", fake_generate_pending)
    out = await svc.run_stale_regen(repo)
    assert seen == [("ev-alert", [])]
    assert out["regenerated"] == 1 and out["candidates"] == 2
