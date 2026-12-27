"""記憶を持つ健全性の所見 (M3: health_findings) の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.ops.findings import Finding, health_findings_enabled, source_sid
from src.storage.run_history import RunHistoryRepository


def test_keeps_first_seen(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "findings.db")
    t1 = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)

    rec1, is_new1 = repo.upsert_finding(
        monitor="collect",
        finding=Finding(
            key="collect.rss_gap",
            severity="warn",
            title="RSS 収集空白 4h",
            detail={"hours": 4},
        ),
        now=t1,
    )
    assert is_new1 is True
    assert rec1.first_seen == t1
    assert rec1.last_seen == t1
    assert rec1.reopen_count == 0

    rec2, is_new2 = repo.upsert_finding(
        monitor="collect",
        finding=Finding(
            key="collect.rss_gap",
            severity="warn",
            title="RSS 収集空白 6h",
            detail={"hours": 6},
        ),
        now=t2,
    )
    assert is_new2 is False
    assert rec2.first_seen == t1
    assert rec2.last_seen == t2
    assert rec2.title == "RSS 収集空白 6h"
    assert rec2.detail == {"hours": 6}
    assert rec2.age_days(t2) == 2


def test_absent_key_is_resolved(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "resolve.db")
    t1 = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 21, 6, 0, tzinfo=UTC)

    repo.upsert_finding(
        monitor="brief",
        finding=Finding(key="brief.missing:morning", severity="critical", title="朝ブリーフ未投稿"),
        now=t1,
    )
    resolved = repo.resolve_missing_findings(monitor="brief", active_keys=set(), now=t2)
    assert len(resolved) == 1
    assert resolved[0].key == "brief.missing:morning"
    assert resolved[0].resolved_at == t2
    assert resolved[0].resolved_by == "auto"
    assert repo.list_findings(state="open") == []
    assert len(repo.list_findings(state="resolved")) == 1


def test_reopen_resets_first_seen(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "reopen.db")
    t1 = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
    t3 = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)

    repo.upsert_finding(
        monitor="collect",
        finding=Finding(key="collect.rss_gap", severity="warn", title="空白"),
        now=t1,
    )
    repo.resolve_missing_findings(monitor="collect", active_keys=set(), now=t2)

    rec, is_new = repo.upsert_finding(
        monitor="collect",
        finding=Finding(key="collect.rss_gap", severity="warn", title="再び空白"),
        now=t3,
    )
    assert is_new is True
    assert rec.first_seen == t3
    assert rec.last_seen == t3
    assert rec.resolved_at is None
    assert rec.reopen_count == 1


def test_ack_manual_resolve_and_purge(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "ops.db")
    t1 = datetime(2026, 9, 1, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 9, 2, 0, 0, tzinfo=UTC)
    t_now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)

    repo.upsert_finding(
        monitor="sources",
        finding=Finding(
            key=f"sources.dead:{source_sid('https://example.invalid/feed')}",
            severity="info",
            title="admin@example.com 向け配信停止",
            detail={"note": "contact admin@example.com"},
        ),
        now=t1,
    )
    rows = repo.list_findings(state="open")
    assert len(rows) == 1
    key = rows[0].key
    assert "admin@example.com" not in rows[0].title
    assert "admin@example.com" not in str(rows[0].detail["note"])

    until = t1 + timedelta(days=7)
    assert repo.ack_finding(key, until=until, note="confirmed") is True
    fetched = repo.get_finding(key)
    assert fetched is not None and fetched.is_acked(t1 + timedelta(days=1)) is True
    assert fetched.is_acked(t1 + timedelta(days=8)) is False

    assert repo.resolve_finding_manual(key, now=t2) is True
    assert repo.resolve_finding_manual(key, now=t2) is False
    assert repo.purge_old_resolved_findings(days=90, now=t_now) == 1
    assert repo.list_findings(state="all") == []


def test_health_findings_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEALTH_FINDINGS", raising=False)
    assert health_findings_enabled() is True
    monkeypatch.setenv("HEALTH_FINDINGS", "1")
    assert health_findings_enabled() is True
    monkeypatch.setenv("HEALTH_FINDINGS", "0")
    assert health_findings_enabled() is False


def test_failed_monitor_does_not_resolve(tmp_path: Path) -> None:
    from src.ops.finding_runner import run_monitors
    from src.ops.findings import Monitor

    repo = RunHistoryRepository(db_path=tmp_path / "fail_mon.db")
    t1 = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 21, 6, 0, tzinfo=UTC)

    ok_mon = Monitor(
        name="collect",
        check=lambda _r, _n: [Finding(key="collect.rss_gap", severity="warn", title="収集空白 4h")],
    )
    run_monitors(repo, [ok_mon], now=t1)
    assert len(repo.list_findings(state="open", monitor="collect")) == 1

    def _boom(_r: RunHistoryRepository, _n: datetime) -> list[Finding] | None:
        raise RuntimeError("db timeout")

    diff = run_monitors(repo, [Monitor(name="collect", check=_boom)], now=t2)
    assert diff.failed_monitors == ("collect",)
    # 既存の所見は解消されない
    assert len(repo.list_findings(state="open", monitor="collect")) == 1
    # jobs.monitor_failed:collect が記録される
    mf = repo.get_finding("jobs.monitor_failed:collect")
    assert mf is not None and mf.is_open and mf.severity == "warn"

    # None を返した場合も解消されない (かつ monitor_failed は増えない)
    diff_none = run_monitors(repo, [Monitor(name="collect", check=lambda _r, _n: None)], now=t2)
    assert diff_none.failed_monitors == ()
    assert len(repo.list_findings(state="open", monitor="collect")) == 1


def test_render_new_before_old(tmp_path: Path) -> None:
    from src.ops.finding_render import render

    repo = RunHistoryRepository(db_path=tmp_path / "render.db")
    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    repo.upsert_finding(
        monitor="collect",
        finding=Finding(key="collect.rss_gap", severity="warn", title="古い警告"),
        now=now - timedelta(days=3),
    )
    repo.upsert_finding(
        monitor="brief",
        finding=Finding(key="brief.missing:morning", severity="critical", title="新しい重大"),
        now=now - timedelta(hours=2),
    )
    repo.upsert_finding(
        monitor="host",
        finding=Finding(key="host.disk_low", severity="critical", title="ディスク逼迫"),
        now=now - timedelta(hours=1),
    )
    repo.upsert_finding(
        monitor="host",
        finding=Finding(key="host.webhook_missing", severity="critical", title="webhook 欠落"),
        now=now - timedelta(hours=1),
    )

    title, body, importance = render(
        repo.list_findings(state="open"), [], fact_line="24h: 10 runs", now=now
    )
    assert importance == "high"
    assert "🔴" in title
    assert body.index("🆕 新規") < body.index("⏳ 未解消")
    assert "新しい重大" in body
    assert "古い警告 (3 日目)" in body
    # host.disk_low は除外されるが host.webhook_missing は含まれる
    assert "ディスク逼迫" not in body
    assert "webhook 欠落" in body


def test_ack_hides_until_expiry(tmp_path: Path) -> None:
    from src.ops.finding_render import render

    repo = RunHistoryRepository(db_path=tmp_path / "ack.db")
    t0 = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
    repo.upsert_finding(
        monitor="sources",
        finding=Finding(key="sources.fetch_error:abc", severity="warn", title="取得失敗"),
        now=t0,
    )
    repo.ack_finding("sources.fetch_error:abc", until=t0 + timedelta(days=3), note="known")

    # 期限内: 本文に出ず「確認済み 1 件」、重要度 low
    _, body_acked, imp_acked = render(
        repo.list_findings(state="open"), [], fact_line="fact", now=t0 + timedelta(days=2)
    )
    assert "取得失敗" not in body_acked
    assert "確認済み 1 件" in body_acked
    assert imp_acked == "low"

    # 期限切れ後: 再び未解消に出て medium
    _, body_expired, imp_expired = render(
        repo.list_findings(state="open"), [], fact_line="fact", now=t0 + timedelta(days=4)
    )
    assert "取得失敗 (4 日目)" in body_expired
    assert imp_expired == "medium"


def test_escalation_after_seven_days_once_per_week(tmp_path: Path) -> None:
    from src.ops.finding_render import render_escalation, select_escalations

    repo = RunHistoryRepository(db_path=tmp_path / "esc.db")
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    repo.upsert_finding(
        monitor="flags",
        finding=Finding(key="flags.overdue:X", severity="warn", title="旗 X 期日超過"),
        now=t0,
    )
    repo.upsert_finding(
        monitor="sources",
        finding=Finding(key="sources.dead:abc", severity="info", title="配信停止"),
        now=t0,
    )

    # 6 日目はまだ段上げしない
    assert select_escalations(repo.list_findings(state="open"), now=t0 + timedelta(days=6)) == []

    # 7 日目は warn のみ段上げ (info は対象外)
    day7 = t0 + timedelta(days=7)
    picked = select_escalations(repo.list_findings(state="open"), now=day7)
    assert [f.key for f in picked] == ["flags.overdue:X"]
    esc_title, esc_body, esc_imp = render_escalation(picked, now=day7)
    assert esc_title == "未解消の所見 (7 日超)"
    assert "旗 X 期日超過 (7 日目)" in esc_body
    assert esc_imp == "medium"

    # 段上げ記録後、6 日後 (13 日目) は出ず、7 日後 (14 日目) に再び 1 回だけ出る
    repo.mark_findings_escalated([f.key for f in picked], now=day7)
    assert select_escalations(repo.list_findings(state="open"), now=t0 + timedelta(days=13)) == []
    picked2 = select_escalations(repo.list_findings(state="open"), now=t0 + timedelta(days=14))
    assert [f.key for f in picked2] == ["flags.overdue:X"]


def test_brief_monitor_reports_missing_brief(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.ops.finding_runner import run_monitors
    from src.ops.findings import Monitor
    from src.scheduler.job_registry import JobDef
    from src.ui.services import brief_silence

    repo = RunHistoryRepository(db_path=tmp_path / "brief_mon.db")
    morning = JobDef(
        id="morning-brief",
        kind="pipeline",
        title="朝ブリーフ",
        description="",
        schedule_type="cron",
        hour=6,
        minute=30,
        enabled=True,
    )
    monkeypatch.setattr(brief_silence, "_load_jobs", lambda: [morning])

    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)  # 09:00 JST (> 06:30 + 2h)
    diff = run_monitors(
        repo,
        [Monitor(name="brief", check=brief_silence.check_brief_silence)],  # type: ignore[arg-type]
        now=now,
    )
    assert [f.key for f in diff.new] == ["brief.missing:morning"]
    assert diff.new[0].severity == "critical"


def test_collect_monitor_reports_gaps_and_zero_summaries(tmp_path: Path) -> None:
    from src.ops.finding_runner import run_monitors
    from src.ops.findings import Monitor
    from src.ops.monitors.collect import check_collect
    from src.storage.records import RunRecord

    repo = RunHistoryRepository(db_path=tmp_path / "collect_mon.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    # baseline で要約あり + 直近 48h で 3 回取得あり・要約 0
    base_id = repo.start_run(
        RunRecord(started_at=now - timedelta(days=5), pipeline="grok-briefing", dry_run=False)
    )
    repo.finish_run(
        base_id,
        status="succeeded",
        finished_at=now - timedelta(days=5),
        total_fetched=5,
        summarized=5,
        posted=5,
        marked_read=0,
        error_count=0,
    )
    for h in (2, 10, 20):
        rid = repo.start_run(
            RunRecord(started_at=now - timedelta(hours=h), pipeline="grok-briefing", dry_run=False)
        )
        repo.finish_run(
            rid,
            status="succeeded",
            finished_at=now - timedelta(hours=h),
            total_fetched=4,
            summarized=0,
            posted=0,
            marked_read=0,
            error_count=0,
        )

    diff = run_monitors(repo, [Monitor(name="collect", check=check_collect)], now=now)
    keys = {f.key for f in diff.new}
    assert "collect.rss_gap" in keys
    assert "collect.chain_gap:hourly-collect" in keys
    assert "collect.zero_summaries:grok-briefing" in keys


def test_sources_monitor_reports_fetch_error_denied_and_host_block(tmp_path: Path) -> None:
    import json

    from src.ops.monitors.sources import check_sources
    from src.storage.records import ArticleRecord, RunRecord

    repo = RunHistoryRepository(db_path=tmp_path / "sources_mon.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)

    for _ in range(3):
        repo.upsert_source_fetch_health(
            [("https://dead.example/rss", "DeadFeed", False, "timeout", 0)]
        )

    rid = repo.start_run(RunRecord(started_at=now, pipeline="direct-rss-fetch", dry_run=False))
    for i in range(3):
        repo.add_article(
            ArticleRecord(
                run_id=rid,
                article_id=f"blk-{i}",
                title=f"t{i}",
                url=f"https://blk.example/{i}",
                feed_title="BlockedFeed",
                status="posted",
                created_at=now - timedelta(hours=2),
            )
        )
        repo.update_article_body(
            f"blk-{i}",
            "feed summary",
            source="feed_summary",
            failure_reason="host_blocked",
        )

    hb_path = tmp_path / "host_block_state.json"
    hb_path.write_text(
        json.dumps({"blk.example": {"blocks": 3, "next_probe_at": "2026-12-28T15:00:00+00:00"}}),
        encoding="utf-8",
    )

    findings = check_sources(repo, now, host_block_path=hb_path)
    keys = {f.key for f in findings}
    assert f"sources.fetch_error:{source_sid('https://dead.example/rss')}" in keys
    assert "sources.body_unavailable:BlockedFeed" in keys
    assert "sources.host_blocked:blk.example" in keys


def test_queue_monitor_reports_unsent_notices(tmp_path: Path) -> None:
    from src.ops.monitors.queue import check_queue

    repo = RunHistoryRepository(db_path=tmp_path / "queue_mon.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    repo.record_ops_notice(
        title="old fail", body="b", importance="high", sent=False, when=now - timedelta(hours=30)
    )
    repo.record_ops_notice(
        title="recent fail", body="b", importance="high", sent=False, when=now - timedelta(hours=2)
    )
    findings = check_queue(repo, now)
    assert [f.key for f in findings] == ["notify.unsent"]
    assert findings[0].severity == "warn"
    assert findings[0].detail == {"count": 1}


def test_models_monitor_includes_article_summary_token_cap_and_goldset_failed(
    tmp_path: Path,
) -> None:
    from src.ops.monitors.models import check_models
    from src.scheduler.job_outcome import JobOutcome, legacy_status

    repo = RunHistoryRepository(db_path=tmp_path / "models_mon.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    with repo._connect() as conn:
        for i in range(10):
            conn.execute(
                "INSERT INTO llm_usage (ts, provider, model, step, input_tokens, output_tokens,"
                " hit_token_cap) VALUES (?, 'ollama', 's27', 'article_summary', 100, 50, ?)",
                ((now - timedelta(hours=1)).isoformat(), 1 if i < 2 else 0),
            )
    gs = JobOutcome("degraded", counts={"done": 40, "total": 86}, reason="partial")
    repo.record_job_run("weekly-goldset-eval", status=legacy_status(gs), outcome=gs)

    findings = check_models(repo, now)
    keys = {f.key for f in findings}
    assert "models.token_cap:article_summary" in keys
    assert "eval.goldset_failed" in keys


def test_analysis_data_monitor_reports_stale_products(tmp_path: Path) -> None:
    from src.ops.monitors.analysis_data import check_analysis_data

    repo = RunHistoryRepository(db_path=tmp_path / "analysis_mon.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    findings = check_analysis_data(repo, now)
    keys = {f.key for f in findings}
    assert any(k.startswith("analysis.product_stale:") for k in keys)


def test_surfaces_monitor_reports_stale_and_unreachable(tmp_path: Path) -> None:
    import json

    from src.ops.monitors.surfaces import check_surfaces
    from src.scheduler.job_outcome import JobOutcome, legacy_status

    repo = RunHistoryRepository(db_path=tmp_path / "surf_mon.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    data_dir = tmp_path / "data"
    (data_dir / "public_site_dist" / "data").mkdir(parents=True)
    (data_dir / "public_site_dist" / "data" / "meta.json").write_text(
        json.dumps({"generated_at": (now - timedelta(hours=5)).isoformat()}), encoding="utf-8"
    )
    (data_dir / "deploy_site_last_ok.json").write_text(
        json.dumps({"ts": (now - timedelta(hours=6)).isoformat()}), encoding="utf-8"
    )
    out = JobOutcome("failed", counts={"status": 502}, reason="http_502")
    repo.record_job_run("public-reachability", status=legacy_status(out), outcome=out)

    findings = check_surfaces(repo, now, data_dir=data_dir)
    keys = {f.key for f in findings}
    assert "surfaces.site_stale:public" in keys
    assert "surfaces.site_stale:deploy_site" in keys
    assert "surfaces.unreachable" in keys


def test_surfaces_monitor_reports_export_unknown_keys(tmp_path: Path) -> None:
    import json

    from src.ops.monitors.surfaces import check_surfaces

    repo = RunHistoryRepository(db_path=tmp_path / "surf_unk.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)

    # 12 種の未知キー → 先頭 10 件と件数のみが detail に入る (値は入れない)
    dropped_mirror = {f"/api/v1/demo:field_{i:02d}": i + 1 for i in range(12)}
    (data_dir / "export_report_mirror.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "dropped": dropped_mirror}),
        encoding="utf-8",
    )
    (data_dir / "export_report_public.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "dropped": {"public:news/{id}:extra": 3}}),
        encoding="utf-8",
    )

    findings = check_surfaces(repo, now, data_dir=data_dir)
    unk = [f for f in findings if f.key == "surfaces.export_unknown_key"]
    assert len(unk) == 1
    assert unk[0].severity == "warn"
    assert unk[0].detail["distinct_keys"] == 13
    top_str = str(unk[0].detail["top"])
    assert len(top_str.split(", ")) == 10
    assert top_str.startswith("/api/v1/demo:field_11 (12)")

    # 空になれば所見は出ない (run_monitors で resolved_at が入る)
    (data_dir / "export_report_mirror.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "dropped": {}}), encoding="utf-8"
    )
    (data_dir / "export_report_public.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "dropped": {}}), encoding="utf-8"
    )
    findings_after = check_surfaces(repo, now, data_dir=data_dir)
    assert all(f.key != "surfaces.export_unknown_key" for f in findings_after)


def test_webhooks_monitor_reports_missing_and_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from src.ops.monitors.webhooks import check_webhooks
    from src.tools.channel_registry import ChannelDef

    monkeypatch.setattr(
        "src.config_loader.load_app_config",
        lambda: SimpleNamespace(discord_webhooks={"alert": "https://discord.com/api/webhooks/1/a"}),
    )
    monkeypatch.setattr(
        "src.tools.channel_registry.resolve_webhooks",
        lambda _w: {"alert": "https://discord.com/api/webhooks/1/a", "watch": ""},
    )
    monkeypatch.setattr(
        "src.tools.channel_registry.load_channels",
        lambda **_k: [
            ChannelDef(id="alert", label="Alert", enabled=True, push=True),
            ChannelDef(id="watch", label="Watch", enabled=True, push=True),
            ChannelDef(id="web_only", label="Web", enabled=True, push=False),
        ],
    )
    repo = RunHistoryRepository(db_path=tmp_path / "wh_mon.db")
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    findings = check_webhooks(repo, now, env_path=tmp_path / "missing.env")
    assert len(findings) == 1
    assert findings[0].key == "host.webhook_missing"
    assert findings[0].severity == "critical"
    assert findings[0].detail == {"channels": "watch", "env_file": "missing"}


@pytest.mark.asyncio
async def test_heartbeat_renders_findings_and_escalates_when_flag_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HEALTH_FINDINGS=1 では所見から文面を作り、7 日超は別 1 通で週 1 回だけ段上げする。"""
    from src.scheduler.job_outcome import JobOutcome
    from src.ui.services import source_health

    repo = RunHistoryRepository(db_path=tmp_path / "hb_m3.db")
    old_t = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    now_t = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    repo.upsert_finding(
        monitor="m1",
        finding=Finding(key="flags.drift:FOO", severity="warn", title="旗 FOO がずれている"),
        now=old_t,
    )

    posted: list[tuple[str, str, str]] = []

    async def _fake_post(*, title: str, body: str, importance: str = "medium") -> bool:
        posted.append((title, body, importance))
        return True

    monkeypatch.setenv("HEALTH_FINDINGS", "1")
    monkeypatch.setattr("src.ops.finding_runner.run_monitors", lambda *_a, **_k: None)
    monkeypatch.setattr("src.ui.services.source_health._enabled_rss_feeds", lambda: [])
    monkeypatch.setattr("src.ui.services.ops_notify.post_ops_message", _fake_post)

    res1 = await source_health.run_daily_heartbeat(repo=repo, now=now_t)
    assert isinstance(res1, JobOutcome)
    assert res1.status == "ok"
    assert res1.counts["escalated"] == 1
    assert len(posted) == 2
    assert "日次ヘルスレポート" in posted[0][0]
    assert "⏳ 未解消" in posted[0][1]
    assert posted[1][0] == "未解消の所見 (7 日超)"
    assert "flags.drift:FOO" in posted[1][1]

    # 翌日は段上げ済みのため 1 通 (heartbeat 本体のみ)
    posted.clear()
    res2 = await source_health.run_daily_heartbeat(repo=repo, now=now_t + timedelta(days=1))
    assert isinstance(res2, JobOutcome)
    assert res2.counts["escalated"] == 0
    assert len(posted) == 1


@pytest.mark.asyncio
async def test_heartbeat_keeps_legacy_text_when_flag_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HEALTH_FINDINGS=0 の間は旧文面を保ちつつ所見だけ記録する。"""
    from src.ui.services import source_health

    repo = RunHistoryRepository(db_path=tmp_path / "hb_legacy.db")
    posted: list[tuple[str, str, str]] = []

    async def _fake_post(*, title: str, body: str, importance: str = "medium") -> bool:
        posted.append((title, body, importance))
        return True

    monkeypatch.setenv("HEALTH_FINDINGS", "0")
    monkeypatch.setattr("src.ops.finding_runner.run_monitors", lambda *_a, **_k: None)
    monkeypatch.setattr("src.ui.services.source_health._enabled_rss_feeds", lambda: [])
    monkeypatch.setattr("src.ui.services.ops_notify.post_ops_message", _fake_post)

    await source_health.run_daily_heartbeat(repo=repo, now=datetime(2026, 12, 28, 0, 0, tzinfo=UTC))
    assert len(posted) == 1
    assert posted[0][0] == "💓 daily heartbeat"
