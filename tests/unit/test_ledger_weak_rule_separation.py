"""台帳の弱規則分離・記事非消失 (R3)・弱→強昇格 (M15)・強優先読み出し単体テスト (Commit 4)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.assessment.ledger import _sweep_lifecycle
from src.assessment.situation_store import SituationStore
from src.assessment.stateful import refresh_ledger_assignments
from src.storage.records import ArticleRecord, RunRecord
from src.storage.run_history import RunHistoryRepository


def _now() -> datetime:
    return datetime(2027, 1, 1, 12, 0, tzinfo=UTC)


def _seed_article(
    repo: RunHistoryRepository,
    *,
    run_id: int,
    article_id: str,
    title: str,
    entities: list[tuple[str, str]] | None = None,
) -> None:
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            title=title,
            url=f"https://example.test/{article_id}",
            importance="high",
            status="posted",
            summary=title,
            published_at=_now() - timedelta(hours=1),
        )
    )
    if entities:
        repo.add_article_entities(article_id, entities)


class TestDormantWeakRuleSeparationAndReachabilityR3:
    """M12・M13・R3: dormant への弱規則割当禁止 + 既存/遷移/ゲート通過行の到達性 3 種。"""

    @pytest.mark.asyncio
    async def test_refresh_skips_weak_assignment_on_dormant_but_keeps_strong(
        self, tmp_path: Path
    ) -> None:
        db = tmp_path / "r3_refresh.db"
        repo = RunHistoryRepository(db_path=db)
        store = SituationStore(db_path=db)
        run_id = repo.start_run(RunRecord(started_at=_now(), pipeline="t", dry_run=True))

        # dormant 情勢 (anchor=cve:CVE-2099-1111, タイトル語=SyntheticPortal)
        sit = store.open_situation(
            title="SyntheticPortal 侵入キャンペーンの継続",
            domain="cyber_incident",
            anchors=frozenset({"cve:CVE-2099-1111"}),
            pir_ids=(),
            now_iso=(_now() - timedelta(days=30)).isoformat(),
        )
        store.set_status(sit.situation_id, "dormant")

        # 記事 1: token のみ一致 (強い anchor なし)
        _seed_article(
            repo,
            run_id=run_id,
            article_id="art-weak-token",
            title="SyntheticPortal に関する一般解説記事",
        )
        assigned = await refresh_ledger_assignments(repo=repo, store=store, db_path=db, now=_now())
        assert assigned == 0
        # dormant のまま・reopen されず・記事は assigned_article_ids に入らない (detect-new 到達可)
        assert store.get_situation(sit.situation_id).status == "dormant"  # type: ignore[union-attr]
        assert "art-weak-token" not in store.assigned_article_ids()

        # 記事 2: 強い anchor (CVE) で一致 → dormant でも割当 & active 復帰する
        _seed_article(
            repo,
            run_id=run_id,
            article_id="art-strong-anchor",
            title="新たな悪用報告",
            entities=[("cve", "CVE-2099-1111")],
        )
        assigned2 = await refresh_ledger_assignments(repo=repo, store=store, db_path=db, now=_now())
        assert assigned2 == 1
        assert store.get_situation(sit.situation_id).status == "active"  # type: ignore[union-attr]
        assert "art-strong-anchor" in store.assigned_article_ids()

    def test_r3_preexisting_and_transitioned_dormant_weak_unread_stay_reachable(
        self, tmp_path: Path
    ) -> None:
        """R3 必須テスト: (1) 既存 dormant×token×unread、(2) active→dormant 遷移行が消失しない。"""
        db = tmp_path / "r3_reach.db"
        repo = RunHistoryRepository(db_path=db)
        store = SituationStore(db_path=db)
        run_id = repo.start_run(RunRecord(started_at=_now(), pipeline="t", dry_run=True))
        for aid in ("a-preexist", "a-transitioned", "a-strong-unread", "a-read-weak"):
            _seed_article(repo, run_id=run_id, article_id=aid, title=aid)

        # (1) 既存 dormant 情勢に Commit 4 以前から残る token 未読行
        s_dorm = store.open_situation(
            title="旧休眠情勢",
            domain="cyber_incident",
            anchors=frozenset(),
            pir_ids=(),
            now_iso=_now().isoformat(),
        )
        store.set_status(s_dorm.situation_id, "dormant")
        store.record_assignment(
            situation_id=s_dorm.situation_id,
            article_id="a-preexist",
            added_at=_now().isoformat(),
            assigned_by="token",
        )
        # (2) active 中に nation で割当され、未読のまま休眠遷移した行
        s_trans = store.open_situation(
            title="休眠遷移情勢",
            domain="cyber_incident",
            anchors=frozenset(),
            pir_ids=(),
            now_iso=(_now() - timedelta(days=20)).isoformat(),
        )
        store.record_assignment(
            situation_id=s_trans.situation_id,
            article_id="a-transitioned",
            added_at=(_now() - timedelta(days=19)).isoformat(),
            assigned_by="nation",
        )
        store.set_status(s_trans.situation_id, "dormant")
        # 対照: dormant の強規則未読行 & 読了済み弱規則行
        store.record_assignment(
            situation_id=s_dorm.situation_id,
            article_id="a-strong-unread",
            added_at=_now().isoformat(),
            assigned_by="anchor",
        )
        store.record_assignment(
            situation_id=s_dorm.situation_id,
            article_id="a-read-weak",
            added_at=_now().isoformat(),
            assigned_by="token",
        )
        store.mark_read(
            situation_id=s_dorm.situation_id,
            article_ids=["a-read-weak"],
            read_at=_now().isoformat(),
        )

        # unread_evidence: dormant の弱規則未読は返さない (無自覚な reopen 防止) が強規則未読は返す
        unread = store.unread_evidence(statuses=("active", "dormant"))
        assert unread.get(s_dorm.situation_id) == ["a-strong-unread"]
        assert s_trans.situation_id not in unread

        # assigned_article_ids: dormant×非強規則×未読の 2 記事は除外されるため
        # build_estimate_stateful の pool 走査 (_apply_assign_gate / detect-new) に必ず到達する
        already = store.assigned_article_ids()
        assert "a-preexist" not in already
        assert "a-transitioned" not in already
        assert "a-strong-unread" in already
        assert "a-read-weak" in already

        # (3) ゲート通過後の deferred (touch_situation status='active') 後は unread_evidence に載る
        store.touch_situation(
            s_trans.situation_id, last_evidence_at=_now().isoformat(), status="active"
        )
        unread_after_gate = store.unread_evidence(statuses=("active", "dormant"))
        assert unread_after_gate.get(s_trans.situation_id) == ["a-transitioned"]


class TestStrongPriorityAndUpgradeM14M15:
    """M14 (standing 休眠除外)・M15 (弱→強昇格)・強規則許可リスト優先ソート。"""

    def test_m15_record_assignment_upgrades_weak_to_strong_never_downgrades(
        self, tmp_path: Path
    ) -> None:
        db = tmp_path / "m15.db"
        repo = RunHistoryRepository(db_path=db)
        store = SituationStore(db_path=db)
        run_id = repo.start_run(RunRecord(started_at=_now(), pipeline="t", dry_run=True))
        _seed_article(repo, run_id=run_id, article_id="art-1", title="art-1")

        sit = store.open_situation(
            title="t",
            domain="cyber_incident",
            anchors=frozenset(),
            pir_ids=(),
            now_iso=_now().isoformat(),
        )
        assert store.record_assignment(
            situation_id=sit.situation_id,
            article_id="art-1",
            added_at=_now().isoformat(),
            assigned_by="token",
        )
        # 弱 → 強 (anchor) へ昇格 (既存行のため返り値は False)
        assert not store.record_assignment(
            situation_id=sit.situation_id,
            article_id="art-1",
            added_at=_now().isoformat(),
            assigned_by="anchor",
        )
        with repo._connect() as conn:  # noqa: SLF001
            by = conn.execute(
                "SELECT assigned_by FROM situation_evidence WHERE situation_id=? AND article_id=?",
                (sit.situation_id, "art-1"),
            ).fetchone()["assigned_by"]
        assert by == "anchor"

        # 強 → 弱 (nation) への降格は絶対に起きない
        assert not store.record_assignment(
            situation_id=sit.situation_id,
            article_id="art-1",
            added_at=_now().isoformat(),
            assigned_by="nation",
        )
        with repo._connect() as conn:  # noqa: SLF001
            by2 = conn.execute(
                "SELECT assigned_by FROM situation_evidence WHERE situation_id=? AND article_id=?",
                (sit.situation_id, "art-1"),
            ).fetchone()["assigned_by"]
        assert by2 == "anchor"

    def test_strong_first_ordering_prevents_crowding_out(self, tmp_path: Path) -> None:
        db = tmp_path / "order.db"
        repo = RunHistoryRepository(db_path=db)
        store = SituationStore(db_path=db)
        run_id = repo.start_run(RunRecord(started_at=_now(), pipeline="t", dry_run=True))

        sit = store.open_situation(
            title="t",
            domain="cyber_incident",
            anchors=frozenset(),
            pir_ids=(),
            now_iso=_now().isoformat(),
        )
        # 古い強規則 3 件 (seed/anchor) + 新しい弱規則 5 件 (token/nation)
        t0 = _now() - timedelta(days=10)
        for i, by in enumerate(("seed", "anchor", "anchor")):
            aid = f"strong-{i}"
            _seed_article(repo, run_id=run_id, article_id=aid, title=aid)
            store.record_assessment(
                situation_id=sit.situation_id,
                article_id=aid,
                assessed_at=(t0 + timedelta(hours=i)).isoformat(),
                polarity="supports",
                attribution_basis="vendor_confirmed",
                excerpt="",
                source_tier="vendor",
                assigned_by=by,  # type: ignore[arg-type]
            )
        for i in range(5):
            aid = f"weak-{i}"
            _seed_article(repo, run_id=run_id, article_id=aid, title=aid)
            store.record_assessment(
                situation_id=sit.situation_id,
                article_id=aid,
                assessed_at=(_now() - timedelta(minutes=5 - i)).isoformat(),
                polarity="supports",
                attribution_basis="vendor_confirmed",
                excerpt="",
                source_tier="vendor",
                assigned_by="nation" if i % 2 == 0 else "token",
            )

        # limit=5: 古い強規則 3 件がすべて上位確保され、残り 2 枠に最新弱規則が入る
        items = store.evidence_items(sit.situation_id, limit=5)
        item_ids = [x["article_id"] for x in items]
        assert item_ids[:3] == ["strong-2", "strong-1", "strong-0"]
        assert item_ids[3:] == ["weak-4", "weak-3"]

        art_ids = store.evidence_article_ids(sit.situation_id, limit=4)
        assert art_ids[:3] == ["strong-2", "strong-1", "strong-0"]
        assert len(art_ids) == 4

    def test_m14_standing_situation_never_swept_dormant(self, tmp_path: Path) -> None:
        db = tmp_path / "m14_standing.db"
        RunHistoryRepository(db_path=db)
        store = SituationStore(db_path=db)
        old_iso = (_now() - timedelta(days=120)).isoformat()
        sit = store.open_situation(
            title="常設情報要求テスト",
            domain="cyber_incident",
            anchors=frozenset(),
            pir_ids=(),
            now_iso=old_iso,
            kind="standing",
        )
        dormant, closed = _sweep_lifecycle(store=store, now=_now())
        assert (dormant, closed) == (0, 0)
        assert store.get_situation(sit.situation_id).status == "active"  # type: ignore[union-attr]
