"""DB 衛生の日次バッチ (監査 2026-07-05)。

retention purge が「コンテナ起動時のみ」発火していた問題への対処: deploy が止まると
retention も止まる。深夜の日次 cron で purge 一式を回す (READ_ONLY instance は scheduler
自体を起動しないので二重実行しない)。VACUUM は既存の 30 日 sentinel 制御を流用する。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from src.logging_config import get_logger
from src.scheduler.job_outcome import JobOutcome
from src.tools import env
from src.ui.services import ops_notify

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)


def body_purge_days() -> int:
    """旗 BODY_PURGE_DAYS を読む。未設定・不正値 (負・非数) は 0 (purge しない) に倒す。"""
    raw = env.flag(BODY_PURGE_DAYS_ENV, "0").strip() or "0"
    try:
        days = int(raw)
    except ValueError:
        _log.warning("body_purge_days_invalid", value_type="non_integer")
        return 0
    if days < 0:
        _log.warning("body_purge_days_invalid", value_type="negative")
        return 0
    return days


# situation_detection_log の retention は ledger.py と同一 SSoT (replay の材料、365 日)
# detect_bundles (束ねの記録、M2) は評価の正解づくりに使うので長めに残す
_DETECT_BUNDLES_RETENTION_DAYS = 180
# detect ML の候補ごとの確率 (P0-17) も閾値・top_k の再校正の材料なので同じ 180 日
_DETECT_CANDIDATES_RETENTION_DAYS = 180
# articles.body / body_ja / linked_context の retention。2026-10-29 に既定を「消さない」
# (0) へ変更 (利用者判断 J1: 過去の記事を検索できるよう本文はローカル Tier2 に全て残す)。
# 公開面 (標準・アドバンスド) が本文を持たない関門は不変 (CLAUDE.md §9)。旗
# BODY_PURGE_DAYS: 0 = purge しない / N>0 = N 日より古い本文を GC-root つきで NULL 化。
BODY_PURGE_DAYS_ENV = "BODY_PURGE_DAYS"
# run_logs の保持日数。既定 30 日 (180 日だと 511 MB / 110 万行超へ肥大化するため、
# access_audit 180 日と分離して日次で 30 日ローテーションする、2026-12-19)。
RUN_LOGS_RETENTION_DAYS_ENV = "RUN_LOGS_RETENTION_DAYS"
_DEFAULT_RUN_LOGS_RETENTION_DAYS = 30


def run_logs_retention_days() -> int:
    """旗 RUN_LOGS_RETENTION_DAYS を読む。未設定・不正値 (<=0・非数) は既定 30 日。"""
    raw = env.flag(RUN_LOGS_RETENTION_DAYS_ENV, "").strip()
    if not raw:
        return _DEFAULT_RUN_LOGS_RETENTION_DAYS
    try:
        days = int(raw)
    except ValueError:
        _log.warning("run_logs_retention_days_invalid", value_type="non_integer")
        return _DEFAULT_RUN_LOGS_RETENTION_DAYS
    if days <= 0:
        _log.warning("run_logs_retention_days_invalid", value_type="non_positive")
        return _DEFAULT_RUN_LOGS_RETENTION_DAYS
    return days


def _record_registry_purge_findings(
    repo: RunHistoryRepository,
    *,
    backlog: tuple[str, ...],
    failed: dict[str, str],
    now: datetime,
) -> None:
    """台帳 purge の上限到達・失敗を health_findings へ反映し、解消済みは閉じる (M10)。"""
    from src.ops.findings import Finding
    from src.storage.registry_purge import PURGE_MAX_BATCHES

    active_keys: set[str] = set()
    for table in backlog:
        key = f"data.purge_backlog:{table}"
        active_keys.add(key)
        repo.upsert_finding(
            monitor="registry_purge",
            finding=Finding(
                key=key,
                severity="warn",
                title=f"台帳 purge が上限バッチに到達: {table}",
                detail={"table": table, "max_batches": PURGE_MAX_BATCHES},
            ),
            now=now,
        )
    for table, err in failed.items():
        key = f"data.purge_failed:{table}"
        active_keys.add(key)
        repo.upsert_finding(
            monitor="registry_purge",
            finding=Finding(
                key=key,
                severity="warn",
                title=f"台帳 purge が失敗: {table}",
                detail={"table": table, "error": err[:120]},
            ),
            now=now,
        )
    repo.resolve_missing_findings(monitor="registry_purge", active_keys=active_keys, now=now)


async def run_daily_maintenance(repo: RunHistoryRepository | None = None) -> JobOutcome:
    """日次 DB 衛生: custom purge + 台帳駆動バッチ purge 一式 (M10)。"""
    from src.ops.findings import RESOLVED_RETENTION_DAYS
    from src.storage.config_store import compact_all_config_versions
    from src.storage.data_registry import load_data_registry
    from src.storage.registry_purge import purge_by_registry_detailed
    from src.storage.run_history import RunHistoryRepository
    from src.storage.source_health_hygiene import purge_orphaned_source_fetch_health
    from src.ui.app import DEDUP_RETENTION_DAYS  # 既存の retention 定数を単一 SSoT で流用

    repo = repo or RunHistoryRepository()
    now_maint = datetime.now(UTC)
    purge_tasks: list[tuple[str, Any]] = [
        ("purged_logs", lambda: repo.purge_old_logs(days=run_logs_retention_days())),
        ("purged_dedup", lambda: repo.purge_old_dedup_entries(days=DEDUP_RETENTION_DAYS)),
        (
            "purged_health_findings",
            lambda: repo.purge_old_resolved_findings(days=RESOLVED_RETENTION_DAYS),
        ),
        (
            "purged_source_health",
            lambda: repo.purge_stale_source_health(days=30),
        ),
        (
            "purged_orphaned_source_health",
            lambda: purge_orphaned_source_fetch_health(repo, now=now_maint),
        ),
        (
            "expired_ops_notices",
            lambda: repo.expire_stale_ops_notices(now=now_maint),
        ),
        (
            "compacted_config_versions",
            lambda: sum(compact_all_config_versions(keep_latest=20, db_path=repo.db_path).values()),
        ),
    ]
    if body_purge_days() > 0:
        purge_tasks.append(("purged_bodies", lambda: _purge_bodies(repo)))
    else:
        _log.info("body_purge_disabled", flag=BODY_PURGE_DAYS_ENV)

    purged: dict[str, int] = {}
    purge_errors = 0
    error_names: list[str] = []
    first_error = ""
    for name, fn in purge_tasks:
        try:
            n = fn()
            purged[name] = int(n) if isinstance(n, int) else 0
        except Exception as e:  # noqa: BLE001 — 1 purge の失敗で残りの purge を止めない (M2)
            purge_errors += 1
            error_names.append(name)
            if not first_error:
                first_error = f"{name}: {type(e).__name__}: {e}"
            _log.error("daily_maintenance_purge_failed", step=name, error=str(e))
            purged[name] = 0

    now = datetime.now(UTC)
    registry_steps = 1
    try:
        entries, _ = load_data_registry()
        outcome = purge_by_registry_detailed(entries, now=now, db_path=repo.db_path)
        registry_steps = max(1, len(outcome.deleted))
        for table, count in outcome.deleted.items():
            purged[f"purged_{table}"] = count
        for table, err in outcome.failed.items():
            purge_errors += 1
            step_name = f"registry:{table}"
            error_names.append(step_name)
            if not first_error:
                first_error = f"{step_name}: {err}"
        try:
            _record_registry_purge_findings(
                repo,
                backlog=outcome.backlog,
                failed=outcome.failed,
                now=now,
            )
        except Exception as e:  # noqa: BLE001 — finding 記録失敗で衛生バッチを止めない
            _log.warning("registry_purge_findings_failed", error=str(e))
    except Exception as e:  # noqa: BLE001
        purge_errors += 1
        error_names.append("registry_purge")
        if not first_error:
            first_error = f"registry_purge: {type(e).__name__}: {e}"
        _log.error("daily_maintenance_purge_failed", step="registry_purge", error=str(e))

    purged.setdefault("purged_bodies", 0)
    purged["purged_detection_log"] = _purge_detection_log(repo)

    # 評価資産退避・主体補完・本文劣化チェック (個別に fail-safe)
    try:
        from src.storage.asset_export import export_eval_assets

        export_eval_assets(repo)
    except Exception as e:  # noqa: BLE001
        _log.warning("daily_maintenance_asset_export_failed", error=str(e))

    backfill = 0
    try:
        backfill = _run_subject_backfill_safety_net(repo)
    except Exception as e:  # noqa: BLE001
        _log.warning("daily_maintenance_subject_backfill_failed", error=str(e))

    degraded_feeds: list[str] = []
    try:
        degraded_feeds = await _check_feed_extraction_degradation(repo)
    except Exception as e:  # noqa: BLE001
        _log.warning("daily_maintenance_degradation_check_failed", error=str(e))

    # Step C (4B): 軽量 FIRST EPSS 日次同期 (テスト時は外部通信を抑止、イベントループ非阻害)
    if not env.flag("PYTEST_CURRENT_TEST", ""):
        try:
            import asyncio

            from src.cti.lane_persistence import recompute_lanes_for_cves
            from src.tools.epss_client import sync_epss_for_repo

            def _run_epss_sync() -> Any:
                epss_res = sync_epss_for_repo(repo)
                if epss_res.updated > 0:
                    with repo._connect() as con:  # noqa: SLF001
                        promoted = [
                            str(r["cve_id"])
                            for r in con.execute(
                                "SELECT cve_id FROM cve_epss WHERE epss >= 0.50 "
                                "OR (epss_7d_ago IS NOT NULL AND (epss - epss_7d_ago) >= 0.25)"
                            ).fetchall()
                        ]
                    if promoted:
                        recompute_lanes_for_cves(repo, promoted)
                return epss_res

            epss_res = await asyncio.to_thread(_run_epss_sync)
            _log.info(
                "daily_epss_sync_done",
                targets=epss_res.target_cves,
                updated=epss_res.updated,
                delta_enabled=epss_res.delta_enabled,
            )
        except Exception as e:  # noqa: BLE001
            _log.warning("daily_maintenance_epss_sync_failed", error=type(e).__name__)

    purged_rows = sum(purged.values())
    _log.info(
        "daily_maintenance_done",
        **purged,
        purge_errors=purge_errors,
        subject_backfilled=backfill,
        degraded_feeds=degraded_feeds,
    )
    counts = {"purge_errors": purge_errors, "purged_rows": purged_rows}
    if purge_errors >= len(purge_tasks) + registry_steps:
        return JobOutcome("failed", counts=counts, reason=first_error[:200])
    if purge_errors > 0:
        return JobOutcome(
            "degraded",
            counts=counts,
            reason=f"failed: {','.join(error_names)}"[:200],
        )
    return JobOutcome("ok", counts=counts)


_FEED_DEGRADATION_MIN_ARTICLES = 15
_FEED_DEGRADATION_RATIO = 0.80
_NOTICE_LOOKBACK = 5000


_DEGRADED_TITLE = "本文が取れない媒体: "
_RECOVERED_TITLE = "本文が取れるようになった媒体: "


async def _check_feed_extraction_degradation(repo: RunHistoryRepository) -> list[str]:
    """直近 7 日の 8 割以上で本文が取れていない媒体を返し、状態が変わったときだけ ops へ知らせる。

    前回の状態は ops_notices の最後の通知から読む。記事が足りない媒体 (購読停止を含む) は
    判定しない。
    """
    since = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    with repo._connect() as con:  # noqa: SLF001
        rows = con.execute(
            """
            SELECT feed_title,
                   COUNT(*) AS total,
                   SUM(CASE WHEN status = 'extract_failed' OR body_source = 'feed_summary'
                            THEN 1 ELSE 0 END) AS bad
              FROM articles
             WHERE datetime(created_at) >= datetime(?)
               AND feed_title IS NOT NULL AND feed_title <> ''
             GROUP BY feed_title
            HAVING COUNT(*) >= ?
            """,
            (since, _FEED_DEGRADATION_MIN_ARTICLES),
        ).fetchall()
    # 新しい順なので、最初に見つかった通知がいまの状態
    titles = [n["title"] for n in repo.list_ops_notices(limit=_NOTICE_LOOKBACK)]
    degraded: list[str] = []
    for r in rows:
        feed, total, bad = str(r["feed_title"]), int(r["total"]), int(r["bad"] or 0)
        is_degraded = bad / total >= _FEED_DEGRADATION_RATIO
        if is_degraded:
            degraded.append(feed)
        states = (_DEGRADED_TITLE + feed, _RECOVERED_TITLE + feed)
        was_degraded = next((t for t in titles if t in states), None) == states[0]
        if is_degraded != was_degraded:
            await ops_notify.post_ops_message(
                title=states[0] if is_degraded else states[1],
                body=f"直近 7 日の {total} 件中 {bad} 件で本文が取れず、RSS の概要だけです。",
            )
    return degraded


def _run_subject_backfill_safety_net(repo: RunHistoryRepository) -> int:
    """犯行声明突合による主体補完の日次安全網。失敗は 0 (fail-open)。"""
    try:
        from src.cti.subject_backfill import run_subject_backfill

        return run_subject_backfill(repo).filled
    except Exception as e:  # noqa: BLE001 — 補完の失敗で衛生バッチを止めない
        _log.warning("subject_backfill_safety_net_failed", error=str(e))
        return 0


def _purge_bodies(repo: RunHistoryRepository) -> int:
    """本文の purge。旗 0 (既定) では呼ばず、スキップを 1 行ログに残す。"""
    days = body_purge_days()
    if days == 0:
        _log.info("body_purge_disabled", flag=BODY_PURGE_DAYS_ENV)
        return 0
    return repo.purge_article_bodies_older_than(days=days)


def _purge_detection_log(repo: RunHistoryRepository) -> int:
    """situation_detection_log の 365 日 retention (台帳稼働時のみ意味を持つ)。

    detect_bundles の purge は別の try (こちらの失敗で本流の purge を止めない)。
    """
    from src.assessment.ledger import _DETECTION_LOG_RETENTION_DAYS
    from src.assessment.situation_store import SituationStore

    try:
        cutoff = (datetime.now(UTC) - timedelta(days=_DETECTION_LOG_RETENTION_DAYS)).isoformat()
        store = SituationStore(db_path=repo.db_path)
        purged = store.purge_detection_log(before_iso=cutoff)
    except Exception as e:  # noqa: BLE001 — 台帳不在/未初期化でも他の purge は継続
        _log.warning("detection_log_purge_skipped", error=type(e).__name__)
        return 0
    try:
        bundles_cutoff = (
            datetime.now(UTC) - timedelta(days=_DETECT_BUNDLES_RETENTION_DAYS)
        ).isoformat()
        bundles = store.purge_detect_bundles(before_iso=bundles_cutoff)
        _log.info("detect_bundles_purged", purged=bundles)
    except Exception as e:  # noqa: BLE001 — 記録表の purge 失敗は衛生バッチを止めない
        _log.warning("detect_bundles_purge_failed", error=type(e).__name__)
    try:
        cand_cutoff = (
            datetime.now(UTC) - timedelta(days=_DETECT_CANDIDATES_RETENTION_DAYS)
        ).isoformat()
        cands = store.purge_detect_candidates(before_iso=cand_cutoff)
        _log.info("detect_candidates_purged", purged=cands)
    except Exception as e:  # noqa: BLE001 — 記録表の purge 失敗は衛生バッチを止めない
        _log.warning("detect_candidates_purge_failed", error=type(e).__name__)
    return purged
