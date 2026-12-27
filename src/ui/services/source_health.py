"""feed 死活検知 + 日次 heartbeat の内容生成 (監査 2026-07-05 P2)。

「エラーにならない失敗」(feed の恒常無産出) は run の成否からは見えない —
CISA KEV advisories が 6 週間無音でも全 run が succeeded だった実測病理への対処:

1. per-feed fetch 結果の永続化 (``source_fetch_health``、main.py が run 毎に upsert)
2. enabled なのに N 日間 1 件も産出していない feed の検出 (本モジュール、決定論)
3. 毎日必ず届く 1 通の heartbeat — 「届かないこと自体が異常」の規約を作る
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository, SourceFetchHealth

_log = get_logger(__name__)

# enabled feed がこの日数 1 件も産出しなければ「沈黙」とみなす
SILENT_FEED_THRESHOLD_DAYS = 14
# 毎時 run で丸 1 日連続 fetch 失敗 = fetch 異常 (無産出との区別)
_FETCH_BROKEN_CONSECUTIVE = 24


@dataclass(frozen=True)
class SilentFeed:
    """沈黙している enabled feed 1 件。"""

    name: str
    url: str
    # fetch_error=取得自体が失敗 / no_entries=取得成功だが entry 0 件 (parse 異常疑い) /
    # no_yield=entry はあるが記事が入っていない (ソース側静穏 or 選別で落ちている)
    kind: str
    last_article_at: datetime | None
    consecutive_failures: int


def detect_silent_feeds(
    enabled_feeds: list[tuple[str, str]],
    latest_article_by_url: dict[str, datetime],
    health_by_url: dict[str, SourceFetchHealth],
    *,
    now: datetime,
    threshold_days: int = SILENT_FEED_THRESHOLD_DAYS,
) -> list[SilentFeed]:
    """enabled なのに直近 N 日産出ゼロの feed を決定論検出する (name 昇順)。"""
    cutoff = now - timedelta(days=threshold_days)
    out: list[SilentFeed] = []
    for name, url in enabled_feeds:
        latest = latest_article_by_url.get(url)
        if latest is not None and latest >= cutoff:
            continue
        health = health_by_url.get(url)
        failures = health.consecutive_failures if health else 0
        if failures >= _FETCH_BROKEN_CONSECUTIVE:
            kind = "fetch_error"
        elif health is not None and health.last_ok_at and health.last_article_count == 0:
            kind = "no_entries"
        else:
            kind = "no_yield"
        out.append(
            SilentFeed(
                name=name,
                url=url,
                kind=kind,
                last_article_at=latest,
                consecutive_failures=failures,
            )
        )
    return sorted(out, key=lambda s: s.name)


_MAX_NAMES_IN_HEARTBEAT = 8


def build_heartbeat_text(
    *,
    run_counts: dict[str, int],
    silent: list[SilentFeed],
    feeds_total: int,
    fill_line: str | None = None,
    standing_line: str | None = None,
    products_line: str | None = None,
    proposals_line: str | None = None,
    external_tier_line: str | None = None,
    chain_gap_line: str | None = None,
    zero_output_line: str | None = None,
    extra_lines: tuple[str | None, ...] = (),
) -> tuple[str, str, str]:
    """heartbeat の (title, body, importance) を組み立てる (純粋関数)。

    fill_line = 抽出 fill-rate 番兵 (供給網ヘルス、有機的結合監査 R1)。
    standing_line = standing 常設情報要求のサマリ (収穫数 / 最終評価日)。
    products_line = 製品鮮度 dead-man (週次総括/recap/spotlight/月次、監査 2026-07-16:
    weekly 9 日間欠落を誰も検知できなかった穴の閉鎖)。
    proposals_line = アクター提案の滞留 (人承認キューは pull 専用のため注意誘導が必要)。
    external_tier_line = 外部ティアが黙って fallback し続けていないか (2026-08-30)。
    zero_output_line = 取得ありで要約 0 件が続く収集 (2026-11-18、``zero_output_watch``)。
    extra_lines = 見張りの行 (2026-11-20 以降の新しい見張りはここへ足す — 引数を増やさない)。
    ⚠️ を含む行があれば重要度を medium にする。
    """
    ok = run_counts.get("succeeded", 0)
    partial = run_counts.get("partial_failure", 0)
    failed = run_counts.get("failed", 0)
    parts = [
        f"24h run: ✅{ok} ⚠️{partial} ❌{failed}",
        f"RSS feeds: 沈黙 {len(silent)}/{feeds_total}",
    ]
    if fill_line:
        parts.append(fill_line)
    if standing_line:
        parts.append(standing_line)
    if products_line:
        parts.append(products_line)
    if proposals_line:
        parts.append(proposals_line)
    if external_tier_line:
        parts.append(external_tier_line)
    if chain_gap_line:
        parts.append(chain_gap_line)
    if zero_output_line:
        parts.append(zero_output_line)
    parts.extend(line for line in extra_lines if line)
    if silent:
        names = ", ".join(s.name for s in silent[:_MAX_NAMES_IN_HEARTBEAT])
        if len(silent) > _MAX_NAMES_IN_HEARTBEAT:
            names += f" …他 {len(silent) - _MAX_NAMES_IN_HEARTBEAT} 件"
        parts.append(f"⚠️ {SILENT_FEED_THRESHOLD_DAYS}日以上無産出: {names}")
    has_line_warn = any(
        line and "⚠️" in line
        for line in (
            fill_line,
            products_line,
            proposals_line,
            external_tier_line,
            chain_gap_line,
            zero_output_line,
            *extra_lines,
        )
    )
    importance = "medium" if (silent or failed or has_line_warn) else "low"
    return ("💓 daily heartbeat", " · ".join(parts), importance)


# 製品鮮度 dead-man の閾値 (日)。週次系はスケジュール間隔 7 日 + 猶予 2 日。
_PRODUCT_FRESHNESS_LIMITS: tuple[tuple[str, str, str, int], ...] = (
    ("週次総括", "status_synthesis", "WHERE period_type='weekly'", 9),
    ("recap", "weekly_recaps", "", 9),
    ("spotlight", "pir_spotlight", "", 9),
    # 事象ニュースは毎時生成。2026-08-24: 結合信号 entity の取得誤りで **生成が
    # 一度も起きないまま毎時 succeeded を返し続け**、利用者の指摘まで気付けなかった。
    # 実測の期待収量は 3-4 件/日なので、2 日ゼロは異常。
    ("事象ニュース", "event_item_versions", "", 2),
)


#: 外部ティアが黙って fallback し続けているとみなす時間。
#: 枠 (4-5 時間の転がる窓) で退くのは正常なので、それを超える幅を取る。
_EXTERNAL_TIER_STALE_HOURS = 8


def _build_external_tier_line(repo: RunHistoryRepository) -> str | None:
    """意図した腕で動いているか (2026-08-30 の穴の閉鎖)。

    bridge の認証が切れ、**15 時間すべての外部呼出がローカルへ落ちていた**のに、
    ジョブは毎回 succeeded を返すので死活は緑のままだった。
    ⭐ **「動いている」と「意図した腕で動いている」は別**。

    見るのは「最後の生成」と「最後に外部で成功した生成」の**開き**。差で見れば、
    Mac が眠って生成そのものが止まっている間は誤検知しない (両方が同じだけ古くなる)。
    外部モデルを割り当てていない構成では何も言わない。
    """
    try:
        from src.tools.model_tiers import Tier, resolve_tier_model

        assigned = resolve_tier_model(Tier.NARRATIVE)
        if not any(assigned.startswith(p) for p in ("claudecode:", "anthropic:")):
            return None  # ローカル構成 — 監視する対象が無い
        with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用
            # ⚠ **集約列には必ず別名を付ける。** PG は行を dict で返すので、
            #    別名の無い MAX(...) が 2 つあると同じキーで潰れ、2 列目が消える
            #    (SQLite は通るので単体テストをすり抜けた。2026-08-31 に本番で踏んだ)。
            # ⚠ LIKE のパターンも引数で渡す (SQL 文中の `%` は psycopg が解釈する)。
            row = conn.execute(
                "SELECT MAX(generated_at) AS last_any, "
                "MAX(CASE WHEN model NOT LIKE ? AND (model LIKE ? OR model LIKE ?) "
                "THEN generated_at END) AS last_ok FROM event_item_versions",
                ("%→%", "claudecode:%", "anthropic:%"),
            ).fetchone()
        if not row or not row["last_any"]:
            return None  # 生成が一度も無い = 製品鮮度 dead-man の担当
        last_any = datetime.fromisoformat(str(row["last_any"])).astimezone(UTC)
        if not row["last_ok"]:
            return f"⚠️外部ティア({assigned}): 成功記録なし"
        last_ok = datetime.fromisoformat(str(row["last_ok"])).astimezone(UTC)
        gap_h = (last_any - last_ok).total_seconds() / 3600
        if gap_h > _EXTERNAL_TIER_STALE_HOURS:
            return f"⚠️外部ティア({assigned}): {gap_h:.0f}h ローカルへ落ち続けている"
        return f"外部ティア({assigned}): 正常 (最終成功 {gap_h:.0f}h 前)"
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を止めない
        _log.warning("external_tier_line_failed", error=str(e))
        return None


def _build_product_freshness_line(repo: RunHistoryRepository) -> str | None:
    """製品鮮度 dead-man 1 行 (監査 2026-07-16: weekly 9 日間欠落の無検知への恒久対処)。

    定期製品 (週次総括 / recap / spotlight / 月次総括) の最終生成からの経過日数を表示し、
    閾値超に ⚠️ を付ける (importance 昇格は build_heartbeat_text 側)。失敗は None。
    """
    try:
        now = datetime.now(UTC)
        frags: list[str] = []
        with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用
            for label, table, where, limit_days in _PRODUCT_FRESHNESS_LIMITS:
                row = conn.execute(
                    f"SELECT MAX(generated_at) FROM {table} {where}"  # noqa: S608 — 定数表
                ).fetchone()
                latest = row[0] if row else None
                if not latest:
                    frags.append(f"⚠️{label} 未生成")
                    continue
                age_days = (now - datetime.fromisoformat(str(latest)).astimezone(UTC)).days
                mark = "⚠️" if age_days > limit_days else ""
                frags.append(f"{mark}{label} {age_days}d")
        return "製品鮮度: " + " / ".join(frags)
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を止めない
        _log.warning("product_freshness_line_failed", error=str(e))
        return None


#: 毎時チェーンがこの時間以上空いたら欠落とみなす (毎時 interval + 猶予 2h)
_CHAIN_GAP_HOURS = 3
_CHAIN_GAP_WINDOW_HOURS = 24
_CHAIN_JOB_ID = "hourly-collect"


def detect_chain_gaps(
    ran_ats: list[datetime],
    *,
    now: datetime,
    window_hours: int = _CHAIN_GAP_WINDOW_HOURS,
    min_gap_hours: int = _CHAIN_GAP_HOURS,
) -> list[tuple[datetime, datetime]]:
    """窓内で実行記録が min_gap_hours 以上空いた区間 (開始, 終了) を返す (純粋関数)。

    窓の両端も区間として数える (直近まで動いていない = 現在進行中の欠落)。
    """
    start = now - timedelta(hours=window_hours)
    points = sorted([start, *[t for t in ran_ats if start <= t <= now], now])
    limit = timedelta(hours=min_gap_hours)
    return [(a, b) for a, b in zip(points, points[1:], strict=False) if b - a >= limit]


def _build_chain_gap_line(repo: RunHistoryRepository) -> str | None:
    """毎時チェーンの欠落 1 行 (2026-10-10 監査: 7 時間の欠落で夕ブリーフが 5 時間遅れた)。

    ホストの停止・デプロイ・スケジューラ停止は個々の run 成否に現れないため、
    実行記録の時刻の空きで検知する。
    """
    try:
        now = datetime.now(UTC)
        since = (now - timedelta(hours=_CHAIN_GAP_WINDOW_HOURS)).isoformat()
        with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用
            rows = conn.execute(
                "SELECT ran_at FROM job_run_log WHERE job_id = ? AND ran_at >= ?",
                (_CHAIN_JOB_ID, since),
            ).fetchall()
        ran_ats = [datetime.fromisoformat(str(r["ran_at"])).astimezone(UTC) for r in rows]
        gaps = detect_chain_gaps(ran_ats, now=now)
        if not gaps:
            return "毎時チェーン: 欠落なし"
        jst = timedelta(hours=9)
        frags = [
            f"{(a + jst):%H:%M}→{(b + jst):%H:%M}({(b - a).total_seconds() / 3600:.0f}h)"
            for a, b in gaps
        ]
        return "⚠️毎時チェーン欠落(JST): " + ", ".join(frags)
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を止めない
        _log.warning("chain_gap_line_failed", error=str(e))
        return None


# アクター提案滞留の WARN 閾値 (件数 / 最古日数)
_PROPOSALS_WARN_COUNT = 10
_PROPOSALS_WARN_AGE_DAYS = 14


def _build_proposals_line(repo: RunHistoryRepository) -> str | None:
    """アクター提案 (人承認キュー) の滞留 1 行 (pending 0 件なら None)。

    確定帰属は人承認のみ (自動化しない) — キューの成長を注意経路に載せるのが対処
    (監査 2026-07-16: pending 33 件が 23 日間無決裁で堆積していた)。
    """
    try:
        with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用
            row = conn.execute(
                "SELECT COUNT(*), MIN(created_at) FROM actor_update_proposals"
                " WHERE status='pending'"
            ).fetchone()
        pending = int(row[0] or 0)
        if pending == 0:
            return None
        oldest_days = 0
        if row[1]:
            oldest = datetime.fromisoformat(str(row[1])).astimezone(UTC)
            oldest_days = (datetime.now(UTC) - oldest).days
        warn = pending >= _PROPOSALS_WARN_COUNT or oldest_days >= _PROPOSALS_WARN_AGE_DAYS
        mark = "⚠️" if warn else ""
        return f"{mark}アクター提案 pending {pending} 件 (最古 {oldest_days}d、要レビュー)"
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を止めない
        _log.warning("proposals_line_failed", error=str(e))
        return None


def _build_standing_line() -> str | None:
    """standing 常設のサマリ 1 行 (flag off / 未開設 / 失敗は None)。"""
    try:
        from src.ui.services.standing_posture import build_standing_posture

        cards = build_standing_posture()
        if not cards:
            return None
        evidence = sum(int(c.get("evidence_related_30d") or 0) for c in cards)
        assessed = [str(c.get("assessed_at") or "") for c in cards if c.get("assessed_at")]
        last = max(assessed)[:10] if assessed else "未評価"
        return f"standing: {len(cards)}件 証拠30d {evidence} / 最終評価 {last}"
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を壊さない
        _log.warning("heartbeat_standing_line_failed", error=str(e)[:80])
        return None


def _enabled_rss_feeds() -> list[tuple[str, str]]:
    """enabled な RSS feed の (name, url) 一覧 (SSoT=DB config)。"""
    from src.sources import source_store

    entries = source_store.load_entries("rss")
    return [
        (str(e.get("name") or e.get("url") or ""), str(e.get("url") or ""))
        for e in entries
        if e.get("enabled", True) and e.get("url")
    ]


async def run_daily_heartbeat(
    *,
    repo: RunHistoryRepository | None = None,
    now: datetime | None = None,
) -> object:
    """日次 heartbeat: run サマリ + 沈黙 feed を ops チャンネルに 1 通投稿し JobOutcome を返す。

    ``HEALTH_FINDINGS=1`` のときは M3 所見から文面を組み立て、7 日超未確認の所見があれば
    別 1 通で段上げ通知を送る。``HEALTH_FINDINGS=0`` の間は所見の記録のみ行い旧文面を出す。
    失敗しても例外は上げない (scheduler job を殺さない)。
    """
    from src.ops.findings import health_findings_enabled
    from src.scheduler.job_outcome import JobOutcome

    try:
        active_repo = repo or RunHistoryRepository()
        now_dt = datetime.now(UTC) if now is None else now.astimezone(UTC)
        open_findings_count = 0
        try:
            from src.ops.finding_runner import run_monitors

            run_monitors(active_repo, now=now_dt)
            open_findings_count = len(active_repo.list_findings(state="open"))
        except Exception as e:  # noqa: BLE001 — 所見の記録失敗で heartbeat を止めない
            _log.warning("health_findings_record_failed", error=str(e)[:200])

        run_counts = active_repo.count_runs_by_status_since(hours=24)
        feeds = _enabled_rss_feeds()
        from src.ui.services.ops_notify import post_ops_message

        if health_findings_enabled():
            from src.ops.finding_render import render, render_escalation, select_escalations

            succeeded = run_counts.get("succeeded", 0) + run_counts.get("partial_failure", 0)
            failed = run_counts.get("failed", 0)
            running = run_counts.get("running", 0)
            fact_line = (
                f"24h runs: 成功 {succeeded} / 失敗 {failed} / 実行中 {running}"
                f" · 監視中フィード {len(feeds)} 件"
            )
            open_findings = active_repo.list_findings(state="open")
            resolved_findings = active_repo.list_findings(state="resolved")
            f_title, f_body, f_importance = render(
                open_findings,
                resolved_findings,
                fact_line=fact_line,
                now=now_dt,
            )
            sent = await post_ops_message(title=f_title, body=f_body, importance=f_importance)
            escalated = 0
            esc_items = select_escalations(open_findings, now=now_dt)
            if esc_items:
                e_title, e_body, e_imp = render_escalation(esc_items, now=now_dt)
                if await post_ops_message(title=e_title, body=e_body, importance=e_imp):
                    active_repo.mark_findings_escalated([f.key for f in esc_items], now=now_dt)
                    escalated = len(esc_items)
            _log.info(
                "daily_heartbeat",
                mode="findings",
                sent=sent,
                open_findings=len(open_findings),
                escalated=escalated,
                run_counts=run_counts,
            )
            counts = {
                "findings": open_findings_count,
                "escalated": escalated,
                "sent": 1 if sent else 0,
            }
            if not sent:
                return JobOutcome("degraded", counts=counts, reason="send_failed")
            return JobOutcome("ok", counts=counts)

        silent = detect_silent_feeds(
            feeds,
            active_repo.latest_article_time_by_feed_url(),
            {h.source_key: h for h in active_repo.list_source_fetch_health()},
            now=now_dt,
        )
        from src.ops.flag_drift import build_flag_drift_line
        from src.ops.runtime_changes import build_runtime_change_line
        from src.ui.services.brief_silence import build_brief_silence_line
        from src.ui.services.collection_gap_watch import build_collection_gap_line
        from src.ui.services.fill_rate_audit import build_heartbeat_fill_line
        from src.ui.services.kev_detection_watch import build_kev_detection_line
        from src.ui.services.kev_rederive_watch import build_kev_rederive_line
        from src.ui.services.ledger_unread_watch import build_ledger_unread_line
        from src.ui.services.output_drift_watch import build_output_drift_line
        from src.ui.services.site_freshness_watch import build_site_freshness_line
        from src.ui.services.token_cap_watch import build_token_cap_line
        from src.ui.services.veto_sample_job import build_veto_sample_line
        from src.ui.services.zero_output_watch import build_zero_output_line

        title, body, importance = build_heartbeat_text(
            run_counts=run_counts,
            silent=silent,
            feeds_total=len(feeds),
            fill_line=build_heartbeat_fill_line(),
            standing_line=_build_standing_line(),
            products_line=_build_product_freshness_line(active_repo),
            proposals_line=_build_proposals_line(active_repo),
            external_tier_line=_build_external_tier_line(active_repo),
            chain_gap_line=_build_chain_gap_line(active_repo),
            zero_output_line=build_zero_output_line(active_repo),
            extra_lines=(
                build_runtime_change_line(active_repo),
                build_ledger_unread_line(active_repo),
                build_collection_gap_line(active_repo),
                build_kev_detection_line(active_repo),
                build_kev_rederive_line(active_repo),
                build_veto_sample_line(),
                build_token_cap_line(active_repo),
                build_output_drift_line(active_repo),
                build_brief_silence_line(),
                build_flag_drift_line(),
                build_site_freshness_line(),
            ),
        )

        sent = await post_ops_message(title=title, body=body, importance=importance)
        _log.info(
            "daily_heartbeat",
            mode="legacy",
            sent=sent,
            silent_feeds=len(silent),
            run_counts=run_counts,
        )
        counts = {"findings": open_findings_count, "sent": 1 if sent else 0}
        if not sent:
            return JobOutcome("degraded", counts=counts, reason="send_failed")
        return JobOutcome("ok", counts=counts)
    except Exception as e:  # noqa: BLE001 — heartbeat 自体の失敗で scheduler を汚さない
        err = f"{type(e).__name__}: {e}"
        _log.error("daily_heartbeat_failed", error=err)
        return JobOutcome("failed", reason=err[:200])
