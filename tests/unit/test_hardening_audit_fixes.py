"""Post–North Star Hardening 実データ・差分監査で見つかった 11 件のバグの回帰テスト。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from src.config_loader import AppConfig
from src.cti.alert_demotion import maybe_demote_alert
from src.cti.claimed_only_guard import CLAIMED_ONLY_PREFIX
from src.cti.event_alert_cooldown import DEFAULT_HISTORY_CHANNELS, find_prior_alert_for_event
from src.cti.lane_persistence import recompute_lanes_for_cves
from src.storage.db_backend import translate_sql
from src.storage.run_history import RunHistoryRepository
from src.tools.discord_publisher import BriefingMessage, DiscordPublisher

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_bug1_stale_event_rows_sql_has_no_percent_literal_and_runs_in_sqlite(
    tmp_path: Path,
) -> None:
    """Bug #1: stale_event_rows() の SQL が PG 翻訳で %s 誤認せず was_split を拾うこと。"""
    db = tmp_path / "test.db"
    repo = RunHistoryRepository(db)
    now = datetime.now(UTC)
    gen_at = (now - timedelta(hours=2)).isoformat()
    after = (now - timedelta(hours=1)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_items (id, status, importance, first_reported_at, last_reported_at, "
            "origin, current_version, created_at, updated_at) "
            "VALUES (?, 'open', 5, ?, ?, 'live', 1, ?, ?)",
            ("ev-1", gen_at, after, gen_at, after),
        )
        conn.execute(
            "INSERT INTO event_item_versions (item_id, version, headline, body_json, "
            "new_facts_json, generated_at, model, prompt_version) "
            "VALUES (?, 1, 'h', '{}', '[]', ?, 'm', 'v1')",
            ("ev-1", gen_at),
        )
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at, join_signal) "
            "VALUES (?, 'a-1', ?, 'retro_split')",
            ("ev-1", after),
        )

    captured_sql: list[str] = []
    orig_connect = repo._connect  # noqa: SLF001

    class _SpyConn:
        def __init__(self, real_cm: Any) -> None:
            self._cm = real_cm
            self._conn: Any = None

        def __enter__(self) -> _SpyConn:
            self._conn = self._cm.__enter__()
            return self

        def __exit__(self, *args: Any) -> Any:
            return self._cm.__exit__(*args)

        def execute(self, sql: str, params: Any = ()) -> Any:
            captured_sql.append(sql)
            return self._conn.execute(sql, params)

    with patch.object(repo, "_connect", side_effect=lambda: _SpyConn(orig_connect())):
        rows = repo.stale_event_rows(active_since=now - timedelta(days=1))

    assert len(rows) == 1
    assert rows[0].item_id == "ev-1"
    assert rows[0].was_split is True
    assert len(captured_sql) == 1
    pg_sql = translate_sql(captured_sql[0])
    assert "STRPOS(" in pg_sql
    assert "%split%" not in pg_sql
    assert pg_sql.count("%s") == 1


def test_bug2_system_notification_chunks_over_2000_chars() -> None:
    """Bug #2 / R4: 全経路の単一出口で 2,000 字超の plain-text を 1,950 字以下へ分割する。"""
    pub = DiscordPublisher(webhook_url="https://discord.com/api/webhooks/1/tok")
    long_bluf = "\n".join(f"- 行 {i:03d}: " + ("あ" * 40) for i in range(60))
    assert len(long_bluf) > 2500
    for msg in (
        BriefingMessage(
            category="system",
            title="日次ヘルスレポート",
            importance="medium",
            summary="summary",
            bluf=long_bluf,
        ),
        BriefingMessage(
            category="vulnerability",
            title="Grok 全体サマリー",
            importance="high",
            summary=long_bluf,
            bluf=long_bluf,
            metadata={"grok_task_id": "t-1"},
        ),
    ):
        hooks = pub._build_webhooks(msg)  # noqa: SLF001
        assert len(hooks) >= 2
        for wh in hooks:
            content = str(wh.content or "")
            assert 0 < len(content) <= 1950


def test_bug3_purge_public_entity_script_bumps_epoch_in_container() -> None:
    """Bug #3: purge_public_entity.sh が本番コンテナ経由で purge epoch を更新する。"""
    script = (_REPO_ROOT / "scripts" / "purge_public_entity.sh").read_text(encoding="utf-8")
    assert "docker exec kuebiko python -c" in script
    assert "bump_public_purge_epoch" in script


def test_bug4_persistence_sets_severity_axes_before_lane_recompute() -> None:
    """Bug #4: persistence.py は severity axes 保存後に lane を再計算する。"""
    src_text = (_REPO_ROOT / "src" / "pipeline" / "persistence.py").read_text(encoding="utf-8")
    idx_axes = src_text.index("dedup_repo.set_severity_axes(")
    idx_lanes = src_text.index("recompute_and_save_article_lanes(dedup_repo, [article_id])")
    assert idx_axes < idx_lanes


def test_bug5_morning_triage_public_safe_filters_and_scrubs(tmp_path: Path) -> None:
    """Bug #5: morning-triage(public_safe=True) が非公開除外と未確認名マスクを行う。"""
    from src.ui.services.morning_triage import build_morning_triage

    db = tmp_path / "triage.db"
    repo = RunHistoryRepository(db)
    now = datetime.now(UTC)
    ts = now.isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO runs (id, pipeline, started_at, status) VALUES (1, 'test', ?, 'done')",
            (ts,),
        )
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, importance, routing_jp, victim_country_iso, "
            "lanes_json, summary, public_suppressed) "
            "VALUES (1, 'a-ok', 'https://ex.test/1', 'ConfirmedCo と SecretLeakOrg への攻撃', "
            "'CISA', 'ransomware', ?, ?, 'posted', 8, 'affected', 'JP', "
            "'[\"A1\"]', 'SecretLeakOrg に言及', 0)",
            (ts, ts),
        )
        conn.execute(
            "INSERT INTO article_victims (article_id, row_idx, name, role, impact, confirmation, "
            "count_scope, size, resolution_source, created_at) "
            "VALUES ('a-ok', 0, 'ConfirmedCo', 'victim', 'breach', 'confirmed', 'single', "
            "'unknown', 'official', ?),"
            "('a-ok', 1, 'SecretLeakOrg', 'victim', 'breach', 'claimed', 'single', "
            "'unknown', 'leak_site', ?)",
            (ts, ts),
        )
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, importance, routing_jp, victim_country_iso, "
            "lanes_json, summary, public_suppressed) "
            "VALUES (1, 'a-sup', 'https://ex.test/2', 'Suppressed Victim', 'CISA', "
            "'ransomware', ?, ?, 'posted', 9, 'affected', 'JP', '[\"A1\"]', 'suppressed', 1)",
            (ts, ts),
        )
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, importance, routing_jp, victim_country_iso, "
            "lanes_json, summary, public_suppressed) "
            "VALUES (1, 'a-rl', 'https://ex.test/3', 'Leak Site Claim', 'ransomware.live', "
            "'ransomware', ?, ?, 'posted', 9, 'affected', 'JP', '[\"A1\"]', 'leak', 0)",
            (ts, ts),
        )

    private_res = build_morning_triage(repo, now=now, public_safe=False)
    private_ids = {
        it["article_id"] for lane in private_res["today_must_read"].values() for it in lane["items"]
    }
    assert {"a-ok", "a-sup", "a-rl"} <= private_ids

    public_res = build_morning_triage(repo, now=now, public_safe=True)
    public_items = [it for lane in public_res["today_must_read"].values() for it in lane["items"]]
    public_ids = {it["article_id"] for it in public_items}
    assert public_ids == {"a-ok"}
    assert "SecretLeakOrg" not in public_items[0]["title"]
    assert "SecretLeakOrg" not in str(public_res)


def test_bug6_ensure_ro_role_grants_readonly_required_tables() -> None:
    """Bug #6: scripts/ensure_ro_role.sh が readonly 必須テーブルを漏れなく含むこと。"""
    script = (_REPO_ROOT / "scripts" / "ensure_ro_role.sh").read_text(encoding="utf-8")
    for required in (
        "dedup_seen_urls",
        "article_embeddings",
        "routing_v2_shadow",
        "kev_rederive_shadow",
        "org_identity_pairs",
    ):
        assert f"'{required}'" in script


@pytest.mark.asyncio
async def test_bug7_cooldown_ignores_watch_history_and_checks_claimed_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bug #7: #watch の過去投稿で初回 #alert を抑制せず、claimed_only でも cooldown が効くこと。"""
    assert DEFAULT_HISTORY_CHANNELS == ("alert", "japan_watch")

    db = tmp_path / "cd.db"
    repo = RunHistoryRepository(db)
    now = datetime.now(UTC)
    ts = now.isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO runs (id, pipeline, started_at, status) VALUES (1, 'test', ?, 'done')",
            (ts,),
        )
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, posted_channel, dedup_key, routing_severity) "
            "VALUES (1, 'a-watch', 'https://ex.test/w', 't', 'CISA', 'vulnerability', "
            "?, ?, 'posted', 'watch', 'cve-2026-9999', 'S2')",
            (ts, ts),
        )
    # #watch 履歴だけでは prior alert 扱いにならない
    assert (
        find_prior_alert_for_event(repo, article_id="new-a", dedup_key="cve-2026-9999", now=now)
        is None
    )

    # #japan_watch 既投稿ありで claimed_only 続報なら cooldown 発火 → #watch へ降格
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, posted_channel, dedup_key, routing_severity, "
            "routing_jp) "
            "VALUES (1, 'a-jw', 'https://ex.test/jw', '【主張・未確認】既報', "
            "'ransomware.live', 'ransomware', ?, ?, 'posted', 'japan_watch', "
            "'jp-event-1', 'S2', 'affected')",
            (ts, ts),
        )
    msg = BriefingMessage(
        category="ransomware",
        title="国内組織への攻撃主張",
        importance="high",
        summary="summary",
        bluf="続報",
        metadata={
            "dedup_key": "jp-event-1",
            "routing_severity": "S2",
            "routing_jp": "affected",
            "severity_axes": {"confirmation": "claimed_only", "exploitation": "none"},
        },
    )
    monkeypatch.setenv("ALERT_DEMOTION_V2", "1")
    res = await maybe_demote_alert(
        msg,
        article_url="https://ex.test/new",
        article_id="a-new-jp",
        category="ransomware",
        feed_title="ransomware.live",
        published_at=now,
        embedding=None,
        config=AppConfig(),
        dedup_repo=repo,
        channel="japan_watch",
    )
    assert res is not None
    assert res.target_channel == "watch"
    assert res.reason == "same_event_cooldown_suppressed"
    assert res.prefixed_title is not None and res.prefixed_title.startswith(CLAIMED_ONLY_PREFIX)


def test_bug8a_list_articles_public_safe_filters_before_limit_offset(tmp_path: Path) -> None:
    """Bug #8a / R1: list_articles(public_safe=True) が LIMIT/OFFSET 前の SQL 層で除外する。"""
    db = tmp_path / "arts_ps.db"
    repo = RunHistoryRepository(db)
    now = datetime.now(UTC)
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO runs (id, pipeline, started_at, status) VALUES (1, 'test', ?, 'done')",
            (now.isoformat(),),
        )
        # 新しい 2 件を非公開 (public_suppressed=1 / ransomware.live)、古い 1 件を公開可にする
        for idx, (aid, feed, sup) in enumerate(
            [("a-sup", "CISA", 1), ("a-rl", "ransomware.live", 0), ("a-ok", "CISA", 0)]
        ):
            ts = (now - timedelta(minutes=idx)).isoformat()
            conn.execute(
                "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
                "published_at, created_at, status, summary, public_suppressed) "
                "VALUES (1, ?, ?, ?, ?, 'ransomware', ?, ?, 'posted', 's', ?)",
                (aid, f"https://ex.test/{aid}", f"Title {aid}", feed, ts, ts, sup),
            )
    # limit=1, offset=0 で非公開 2 件を飛び越えて公開記事 a-ok が 1 件目に返る (欠落ゼロ)
    got = repo.list_articles(public_safe=True, limit=1, offset=0)
    assert [a.article_id for a in got] == ["a-ok"]


def test_bug8b_eventnews_detail_filters_members_and_related_in_public_safe(tmp_path: Path) -> None:
    """Bug #8b: eventnews/{id}?public_safe=1 が非公開構成記事と関連事象を除外する。"""
    from fastapi import Response

    from src.ui.api import eventnews as ev_api

    db = tmp_path / "ev.db"
    repo = RunHistoryRepository(db)
    now = datetime.now(UTC).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO runs (id, pipeline, started_at, status) VALUES (1, 'test', ?, 'done')",
            (now,),
        )
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, summary, public_suppressed) VALUES "
            "(1, 'a-pub', 'https://ex.test/p', 'Public', 'CISA', 'vulnerability', "
            "?, ?, 'posted', 'ok', 0),"
            "(1, 'a-grok', 'https://ex.test/g', 'Grok', 'Grok', 'vulnerability', "
            "?, ?, 'posted', 'grok', 0),"
            "(1, 'a-sec', 'https://ex.test/s', 'Hidden', 'CISA', 'ransomware', "
            "?, ?, 'posted', 'sec', 1)",
            (now, now, now, now, now, now),
        )
        conn.execute(
            "INSERT INTO event_items (id, status, importance, first_reported_at, last_reported_at, "
            "origin, current_version, public_suppressed, created_at, updated_at) VALUES "
            "('ev-main', 'open', 7, ?, ?, 'live', 0, 0, ?, ?),"
            "('ev-child-hidden', 'open', 7, ?, ?, 'live', 0, 1, ?, ?)",
            (now, now, now, now, now, now, now, now),
        )
        conn.execute("UPDATE event_items SET related_to = 'ev-main' WHERE id = 'ev-child-hidden'")
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at) VALUES "
            "('ev-main', 'a-pub', ?), ('ev-main', 'a-grok', ?), ('ev-child-hidden', 'a-sec', ?)",
            (now, now, now),
        )

    fake_req = SimpleNamespace(query_params={"public_safe": "1"}, headers={})
    resp = Response()
    with patch.object(ev_api, "_repo", return_value=repo):
        data = ev_api.get_event_news("ev-main", request=fake_req, response=resp)  # type: ignore[arg-type]

    assert resp.headers.get("X-Public-Safe-Applied") == "1"
    member_ids = [m["article_id"] for m in data["members"]]
    assert member_ids == ["a-pub"]
    assert data["related"]["children"] == []


@pytest.mark.asyncio
async def test_bug9_translate_bg_publishes_body_before_done_status() -> None:
    """Bug #9: _run_translate_bg が body_ja 等を書き込んでから status='done' を公開すること。"""
    from src.ui.api import article_ops

    article_ops._translate_jobs.clear()  # noqa: SLF001
    st = article_ops._TranslateJobState(status="running")  # noqa: SLF001
    article_ops._translate_jobs["art-1"] = st  # noqa: SLF001
    repo = MagicMock()
    progress = SimpleNamespace(done_chunks=2, total_chunks=2, text="翻訳済み", partial_text="")
    with patch.object(article_ops, "translate_body_resumable", return_value=progress):
        await article_ops._run_translate_bg("art-1", "body", MagicMock(), repo, st)  # noqa: SLF001
    assert st.status == "done"
    assert st.body_ja == "翻訳済み"
    repo.update_article_body_ja.assert_called_once_with("art-1", "翻訳済み")


def test_bug10_recompute_lanes_for_cves_chunks_large_lists_and_maintenance_uses_to_thread(
    tmp_path: Path,
) -> None:
    """Bug #10: 大量 CVE の分割クエリと maintenance の to_thread 実行を検証する。"""
    db = tmp_path / "lanes.db"
    repo = RunHistoryRepository(db)
    cves = [f"CVE-2026-{i:04d}" for i in range(450)]
    assert recompute_lanes_for_cves(repo, cves) == 0

    from src.ui.services import maintenance

    src_text = (_REPO_ROOT / "src" / "ui" / "services" / "maintenance.py").read_text(
        encoding="utf-8"
    )
    assert "asyncio.to_thread(_run_epss_sync)" in src_text
    assert asyncio.iscoroutinefunction(maintenance.run_daily_maintenance)


@pytest.mark.parametrize("path_rel", ["frontend/src/App.tsx"])
def test_bug11_chunk_error_boundary_resets_on_pathname(path_rel: str) -> None:
    """Bug #11: ChunkErrorBoundary が pathname 変化で自動リセットされる key を持つこと。"""
    text = (_REPO_ROOT / path_rel).read_text(encoding="utf-8")
    assert "<ChunkErrorBoundary key={pathname}>" in text
