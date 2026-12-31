"""FastAPI アプリ (Phase 1.5)。

エントリポイント:
    uvicorn src.ui.app:app --host 127.0.0.1 --port 8000

CLAUDE.md §11/§12 に従う:
- 127.0.0.1 のみバインド (起動コマンドで強制、Docker compose の ports でも強制)
- 認証なし (単独 Mac / 単独ユーザ前提)
- 編集対象 allowlist は src/ui/services/file_editor.py で実装
- シークレットマスクは src/ui/services/env_editor.py で実装

設計:
- AppState (app.state) に依存サービス (config, repo, scheduler, runner) を保持
- ルータは app.state を読み取る
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Receive, Scope, Send

from src.config_loader import load_pipelines
from src.logging_config import get_logger
from src.scheduler.scheduler import BriefingScheduler, ScheduledPipeline
from src.storage.records import TriggerSource
from src.storage.run_history import RunHistoryRepository
from src.tools import env
from src.ui.read_only_policy import build_read_only_middleware, request_auth_state
from src.ui.routers import config as config_router
from src.ui.routers import dashboard as dashboard_router
from src.ui.routers import health as health_router
from src.ui.routers import history as history_router
from src.ui.routers import intel_graph as intel_graph_router
from src.ui.routers import prompts as prompts_router
from src.ui.routers import runs as runs_router
from src.ui.routers import schedule as schedule_router
from src.ui.routers import subscriptions as subscriptions_router
from src.ui.routers.auth import build_auth_router
from src.ui.security_middleware import install_security_middlewares
from src.ui.services.cf_access import AccessVerifier, load_access_config
from src.ui.services.file_editor import FileEditor
from src.ui.services.pipeline_runner import PipelineRunner

_log = get_logger(__name__)

# static の絶対パス
_PKG_DIR = Path(__file__).resolve().parent
STATIC_DIR = _PKG_DIR / "static"

# Phase 5B: DB 肥大化対策の設定値
# 90 日: 個人運用での「同じインシデントの follow-up 記事」検出には十分長く、
# embedding 蓄積 (年 ~40MB) を抑える妥協点。`config/.env` で書き換える要件が
# 出てから可変化する (今は YAGNI)。
DEDUP_RETENTION_DAYS = 90
# 30 日: VACUUM はコスト高いので毎回は避ける。月 1 を sentinel ファイル mtime で
# 判定する。
VACUUM_INTERVAL_DAYS = 30


def _maybe_vacuum(
    repo: RunHistoryRepository,
    sentinel: Path,
    interval_days: int = VACUUM_INTERVAL_DAYS,
) -> None:
    """``data/.last_vacuum`` の mtime を見て、N 日以上経過していれば VACUUM する。

    起動時 1 回のみ呼ぶこと。失敗しても起動は止めない (既存 DB が壊れている
    レアケースだけログに残す)。
    """
    from datetime import UTC, datetime

    should_run = True
    if sentinel.exists():
        last = datetime.fromtimestamp(sentinel.stat().st_mtime, tz=UTC)
        if (datetime.now(UTC) - last).days < interval_days:
            should_run = False
    if not should_run:
        return
    try:
        repo.vacuum()
        sentinel.parent.mkdir(parents=True, exist_ok=True)
        sentinel.touch()
        _log.info("db_vacuumed", interval_days=interval_days)
    except Exception as e:  # noqa: BLE001
        _log.warning("db_vacuum_failed", error=str(e))


def _resolve_project_root() -> Path:
    """プロジェクトルートを解決する。コンテナ内では /app、ホストでは git ルート。"""
    # 環境変数で上書き可能 (テスト用)

    if env_root := env.flag("CTI_PROJECT_ROOT"):
        return Path(env_root).resolve()
    # src/ui/app.py → src/ui → src → repo
    return _PKG_DIR.parent.parent


def _collect_scheduled_pipelines() -> list[ScheduledPipeline]:
    """config/pipelines.yaml から自動起動対象の pipeline を抜き出す。"""
    try:
        pipelines = load_pipelines()
    except Exception as e:  # noqa: BLE001
        _log.error("pipelines_yaml_load_failed", error=str(e))
        return []
    out: list[ScheduledPipeline] = []
    for p in pipelines:
        if p.schedule is None or not p.schedule.enabled:
            continue
        out.append(
            ScheduledPipeline(
                name=p.name,
                hour=p.schedule.hour,
                minute=p.schedule.minute,
                enabled=True,
                display_name=f"{p.name} pipeline",
                interval_minutes=p.schedule.interval_minutes,
                interval_offset_minutes=p.schedule.interval_offset_minutes,
                day_of_week=p.schedule.day_of_week,
                day=p.schedule.day,
            ),
        )
    return out


def _collection_suppressed_now(pipeline_name: str) -> bool:
    """いまの発火が重い処理の run 区間に被る収集ジョブか (判定の障害時は抑止しない)。"""
    try:
        from datetime import datetime as _dt
        from zoneinfo import ZoneInfo

        from src.scheduler.job_registry import is_collection_suppressed

        now = _dt.now(ZoneInfo("Asia/Tokyo"))
        dow = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[now.weekday()]
        return is_collection_suppressed(
            pipeline_name,
            now_minute_jst=now.hour * 60 + now.minute,
            weekday=dow,
            day_of_month=now.day,
        )
    except Exception as e:  # noqa: BLE001 — guard 障害で収集自体は止めない
        _log.warning("collection_guard_failed", pipeline=pipeline_name, error=str(e))
        return False


_RUN_POLL_SECONDS = 5


async def wait_for_run(repo: RunHistoryRepository, run_id: int) -> str | None:
    """subprocess run が終わるまで待ち、最終 status を返す (記録が消えていれば None)。"""
    while True:
        await asyncio.sleep(_RUN_POLL_SECONDS)
        rec = repo.get_run(run_id)
        if rec is None:
            return None
        if rec.status != "running":
            return str(rec.status)


def _register_bespoke_jobs(
    scheduler: BriefingScheduler,
    repo: RunHistoryRepository,
    *,
    run_pipeline: Callable[..., Awaitable[int | None]] | None = None,
    cancel_run: Callable[[int], Awaitable[object]] | None = None,
) -> None:
    """job_registry の bespoke / chain ジョブを callable に結び付け registry schedule で登録する。

    callable はコード所有 (user 定義不可 = 安全)。schedule/enabled は registry (DB) が持つ。
    各実行を job_last_run に記録し「いつ最後に走り成否は」を可視化する。enabled 反映
    (無効=pause) は start() 後の apply_job_registry が行う。
    """
    from src.scheduler.job_registry import JobDef, load_jobs

    def _tracked(job_id: str, fn: Callable[[], Awaitable[Any]]) -> Callable[[], Awaitable[None]]:
        async def _run() -> None:
            from src.ops.maintenance_pause import PAUSE_EXEMPT_JOBS, active_pause
            from src.scheduler.job_outcome import JobOutcome, legacy_status, outcome_from_result

            if job_id not in PAUSE_EXEMPT_JOBS and active_pause() is not None:
                _log.info("bespoke_job_skipped_maintenance", job_id=job_id)
                paused = JobOutcome("skipped", reason="maintenance")
                with contextlib.suppress(Exception):
                    repo.record_job_run(
                        job_id,
                        status=legacy_status(paused),
                        detail="skipped maintenance",
                        outcome=paused,
                    )
                return
            # 2026-07-06 堅牢化: 記録は finally で必ず行う (旧実装は record 前に
            # BaseException=CancelledError 等が抜けると job_last_run に何も残らず、
            # bespoke daily job の失敗が完全に不可視だった)。cancellation は伝播させる。
            outcome: JobOutcome = JobOutcome("ok", reason="untyped")
            detail = ""
            # 走り始めを記録 (画面の「実行中」表示。完了時に下の record_job_run が上書き)
            with contextlib.suppress(Exception):
                repo.mark_job_running(job_id)
            try:
                result = await fn()
                outcome = outcome_from_result(result)
                if outcome.reason and not detail:
                    detail = outcome.reason
            except BaseException as e:  # noqa: BLE001 — cancellation 含め記録してから伝播
                detail = f"{type(e).__name__}: {e}"
                outcome = JobOutcome("failed", reason=detail[:200])
                _log.error("bespoke_job_failed", job_id=job_id, error=str(e))
                # 失敗を ops に可視化 (bespoke ジョブは runs 経路の失敗通知に載らないため、
                # ここで明示通知しないと silently 死ぬ)。テスト/READ_ONLY は seam が抑止。
                with contextlib.suppress(Exception):
                    from src.ui.services.ops_notify import post_ops_message

                    await post_ops_message(
                        title=f"🔴 {job_id} ジョブ失敗",
                        body=f"{job_id} 失敗 · {detail[:200]}",
                        importance="high",
                        analyst_note=detail[:300],
                    )
                raise
            finally:
                with contextlib.suppress(Exception):
                    repo.record_job_run(
                        job_id,
                        status=legacy_status(outcome),
                        detail=detail,
                        outcome=outcome,
                    )

        return _run

    async def _ransomware_ingest() -> Any:
        from src.scheduler.job_outcome_adapters import adapt_ransomware_ingest
        from src.sources.ransomware_ingest import run_ingest

        return adapt_ransomware_ingest(await run_ingest())

    async def _pir_rebuild() -> Any:
        from src.pir.llm_judge import judge_pending
        from src.pir.persist import rebuild_pir_entities
        from src.scheduler.job_outcome import JobOutcome

        # 概念 PIR の LLM 主題判定 (incremental)。失敗しても rebuild は続ける —
        # verdict が古い/欠けるだけで照合自体は決定論のまま成立する。
        judge_failed = False
        judged = 0
        judge_errors = 0
        try:
            jres = await judge_pending()
            _log.info("pir_llm_judged", **jres)
            judged = int(jres.get("judged", 0))
            judge_errors = int(jres.get("errors", 0))
        except Exception as e:  # noqa: BLE001 — judge 障害で rebuild を殺さない
            judge_failed = True
            _log.warning("pir_llm_judge_failed", error=str(e))
        rres = rebuild_pir_entities()
        _log.info("pir_persist_rebuilt", **rres)
        rows = int(rres.get("rows", rres.get("entities", 0)))
        counts = {"judged": judged, "errors": judge_errors, "rows": rows}
        if judge_failed:
            return JobOutcome("degraded", counts=counts, reason="judge_failed")
        return JobOutcome("ok", counts=counts)

    async def _pir_judge_hourly() -> Any:
        from src.pir.llm_judge import judge_hourly
        from src.scheduler.job_outcome_adapters import adapt_pir_judge_hourly

        res = await judge_hourly()
        _log.info("pir_llm_judged_hourly", **res)
        return adapt_pir_judge_hourly(res)

    from src.eval.goldset_cron import run_weekly_goldset_eval
    from src.eval.triage_drift import run_weekly_triage_drift
    from src.ui.services.actor_history_distill import run_actor_history_distill
    from src.ui.services.body_refetch_backlog import run_body_refetch_backlog
    from src.ui.services.body_translate_backlog import run_body_translate_backlog
    from src.ui.services.cvss_refresh import run_cvss_refresh
    from src.ui.services.embedding_backfill_job import run_embedding_backfill
    from src.ui.services.eventnews_hourly_job import run_eventnews_hourly
    from src.ui.services.eventnews_merge_job import run_eventnews_merge_hourly
    from src.ui.services.fill_rate_audit import run_weekly_fill_rate_audit
    from src.ui.services.graph_edges_daily import run_graph_edges_daily
    from src.ui.services.kev_rederive_job import run_kev_rederive_shadow
    from src.ui.services.kev_refresh_job import run_kev_refresh_hourly
    from src.ui.services.ledger_reassess_job import run_ledger_reassess_hourly
    from src.ui.services.maintenance import run_daily_maintenance
    from src.ui.services.prompt_governance import run_weekly_prompt_governance
    from src.ui.services.public_reachability import run_public_reachability_check
    from src.ui.services.semantic_gates_job import run_semantic_gates_hourly
    from src.ui.services.severity_axes_job import run_severity_axes_hourly
    from src.ui.services.source_health import run_daily_heartbeat
    from src.ui.services.ua_health import run_ua_health_check
    from src.ui.services.veto_sample_job import run_weekly_veto_sample
    from src.ui.services.victim_record_job import run_victim_record_hourly

    async def _run_goldset_eval() -> Any:
        from src.scheduler.job_outcome_adapters import adapt_goldset_eval

        return adapt_goldset_eval(await run_weekly_goldset_eval())

    async def _job_recovery() -> Any:
        from src.scheduler.job_outcome import JobOutcome
        from src.scheduler.job_recovery import run_job_recovery

        decisions = await run_job_recovery(scheduler, repo.db_path)
        triggered = sum(1 for d in decisions if d.action == "retry")
        gave_up = sum(1 for d in decisions if d.action == "give_up")
        counts = {"triggered": triggered, "gave_up": gave_up}
        if gave_up > 0:
            return JobOutcome("degraded", counts=counts, reason="recovery_gave_up")
        if triggered == 0:
            return JobOutcome("empty", counts=counts)
        return JobOutcome("ok", counts=counts)

    from src.scheduler import job_outcome_adapters as _oadapt

    callables: dict[str, Callable[[], Awaitable[Any]]] = {
        "ransomware-live-ingest": _ransomware_ingest,
        "pir-entity-rebuild": _pir_rebuild,
        "pir-judge-hourly": _pir_judge_hourly,
        "embedding-backfill": _oadapt.wrap_async(
            run_embedding_backfill, _oadapt.adapt_embedding_backfill
        ),
        "eventnews-hourly": _oadapt.wrap_async(
            run_eventnews_hourly, _oadapt.adapt_eventnews_hourly
        ),
        "eventnews-merge": _oadapt.wrap_async(
            run_eventnews_merge_hourly, _oadapt.adapt_eventnews_merge
        ),
        "ledger-reassess-hourly": _oadapt.wrap_async(
            run_ledger_reassess_hourly, _oadapt.adapt_ledger_reassess
        ),
        "severity-axes-hourly": _oadapt.wrap_async(
            run_severity_axes_hourly, _oadapt.adapt_severity_axes
        ),
        "victim-record-hourly": run_victim_record_hourly,
        "kev-refresh-hourly": _oadapt.wrap_async(run_kev_refresh_hourly, _oadapt.adapt_kev_refresh),
        "kev-rederive-shadow": _oadapt.wrap_async(
            run_kev_rederive_shadow, _oadapt.adapt_kev_rederive
        ),
        "semantic-gates-hourly": _oadapt.wrap_async(
            run_semantic_gates_hourly, _oadapt.adapt_semantic_gates
        ),
        "public-reachability": _oadapt.wrap_async(
            run_public_reachability_check, _oadapt.adapt_public_reachability
        ),
        "body-translate-backlog": _oadapt.wrap_async(
            run_body_translate_backlog, _oadapt.adapt_body_translate_backlog
        ),
        "body-refetch-backlog": _oadapt.wrap_async(
            run_body_refetch_backlog, _oadapt.adapt_body_refetch_backlog
        ),
        "ua-health-check": _oadapt.wrap_async(run_ua_health_check, _oadapt.adapt_ua_health),
        "nvd-cvss-refresh": run_cvss_refresh,
        "daily-maintenance": run_daily_maintenance,
        "graph-edges-daily": _oadapt.wrap_async(
            run_graph_edges_daily, _oadapt.adapt_graph_edges_daily
        ),
        "weekly-veto-sample": _oadapt.wrap_async(
            run_weekly_veto_sample, _oadapt.adapt_weekly_veto_sample
        ),
        "daily-heartbeat": run_daily_heartbeat,
        "weekly-fill-rate-audit": run_weekly_fill_rate_audit,
        "weekly-prompt-governance": run_weekly_prompt_governance,
        "weekly-goldset-eval": _run_goldset_eval,
        "weekly-triage-drift": run_weekly_triage_drift,
        "actor-history-distill": _oadapt.wrap_async(
            run_actor_history_distill, _oadapt.adapt_actor_history_distill
        ),
        "job-recovery-watchdog": _job_recovery,
    }
    jobs_by_id = {j.id: j for j in load_jobs()}

    # 毎時チェーン (2026-09-15 ジョブ見直し B): 段 = 既存ジョブ id。bespoke 段は上の callable、
    # pipeline 段は subprocess run を起動して完了を待つ。段の timeout は段自身の max_runtime。
    from src.scheduler.job_chain import ChainStep, run_chain

    async def _await_pipeline(name: str, deadline: float) -> Any:
        from src.scheduler.job_outcome import JobOutcome

        if run_pipeline is None:
            raise RuntimeError("pipeline 段の runner が未配線")
        skip_reason: str | None = None

        def _on_skip(reason: str) -> None:
            nonlocal skip_reason
            skip_reason = reason

        # 段の締め切りを子へ渡す (子が時間内に着手を止めて処理済み分を保存できるように)
        run_id = await run_pipeline(name, deadline=deadline, on_skip=_on_skip)
        if run_id is None:
            if skip_reason == "maintenance":
                return JobOutcome("skipped", reason="maintenance")
            if skip_reason == "suppressed":
                return JobOutcome("skipped", reason="heavy_window")
            if skip_reason == "busy":
                return JobOutcome("skipped", reason="already_running")
            return JobOutcome("failed", reason=skip_reason or "start_failed")
        try:
            status = await wait_for_run(repo, run_id)
        except asyncio.CancelledError:
            # 段の timeout: 待つのをやめるだけでは subprocess が残り次の段と並走する
            if cancel_run is not None:
                await cancel_run(run_id)
            raise
        if status == "failed":
            raise RuntimeError(f"pipeline {name} run {run_id} {status}")
        rec = repo.get_run(run_id)
        if status is None or rec is None:
            return JobOutcome("degraded", reason="run_row_missing")
        counts = {
            "fetched": int(rec.total_fetched),
            "summarized": int(rec.summarized),
            "posted": int(rec.posted),
        }
        if status == "partial_failure" or rec.status == "partial_failure":
            return JobOutcome(
                "degraded",
                counts=counts,
                reason=(rec.note[:200] if rec.note else "partial_failure"),
            )
        if status != "succeeded":
            raise RuntimeError(f"pipeline {name} run {run_id} {status}")
        if rec.total_fetched == 0:
            return JobOutcome("empty", counts=counts)
        return JobOutcome("ok", counts=counts)

    def _pipeline_step(name: str, timeout: float) -> Callable[[], Awaitable[Any]]:
        async def _step() -> Any:
            return await _await_pipeline(name, time.monotonic() + timeout)

        return _step

    def _heavy_aware(sid: str, fn: Callable[[], Awaitable[Any]]) -> Callable[[], Awaitable[Any]]:
        """bespoke 段も pipeline 段と同じ heavy 帯の抑止・保守停止に従う (Ollama 競合回避)。"""

        async def _step() -> Any:
            from src.ops.maintenance_pause import active_pause
            from src.scheduler.job_outcome import JobOutcome

            if active_pause() is not None:
                _log.info("chain_step_skipped_maintenance", pipeline=sid, kind="chain_step")
                return JobOutcome("skipped", reason="maintenance")
            if _collection_suppressed_now(sid):
                _log.info("collection_suppressed_heavy_overlap", pipeline=sid, kind="chain_step")
                return JobOutcome("skipped", reason="heavy_window")
            return await fn()

        return _step

    def _chain_runner(chain: JobDef) -> Callable[[], Awaitable[Any]]:
        steps: list[ChainStep] = []
        for sid in chain.steps:
            sd = jobs_by_id.get(sid)
            timeout = float((sd.max_runtime_minutes if sd else 5) * 60)
            if sid in callables:
                steps.append(ChainStep(sid, _heavy_aware(sid, callables[sid]), timeout))
            else:
                steps.append(ChainStep(sid, _pipeline_step(sid, timeout), timeout))

        async def _run() -> Any:
            from src.scheduler.job_outcome import aggregate, legacy_status

            result = await run_chain(
                chain.id,
                steps,
                record=lambda jid, out, detail: repo.record_job_run(
                    jid, status=legacy_status(out), detail=detail, outcome=out
                ),
                mark_start=repo.mark_job_running,
            )
            return aggregate(result.outcomes)

        return _run

    for chain_def in jobs_by_id.values():
        if chain_def.kind == "chain":
            callables[chain_def.id] = _chain_runner(chain_def)

    for jid, fn in callables.items():
        jd = jobs_by_id.get(jid)
        if jd is None:
            continue
        wrapped = _tracked(jid, fn)
        if jd.schedule_type == "interval" and jd.interval_minutes:
            scheduler.attach_periodic(
                jid,
                wrapped,
                interval_minutes=jd.interval_minutes,
                offset_minutes=jd.offset_minutes or 0,
            )
        elif jd.schedule_type == "cron" and jd.hour is not None:
            scheduler.attach_daily(
                jid,
                wrapped,
                hour=jd.hour,
                minute=jd.minute or 0,
                day_of_week=jd.day_of_week,
            )


async def _warn_missing_resident_models() -> None:
    """起動時、常駐の枠 (S・N) のモデルが Ollama に無ければ警告する (P0-26、失敗は記録のみ)。"""
    from src.config_loader import load_app_config
    from src.tools.emergency_fallback import warn_missing_resident_models
    from src.ui.services.health import list_ollama_models

    try:
        installed = await list_ollama_models(load_app_config().ollama_base_url)
    except Exception as e:  # noqa: BLE001 — Ollama 不達は起動を止めない
        _log.warning("resident_model_check_skipped", error=str(e))
        return
    warn_missing_resident_models(installed)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """起動時に scheduler を立ち上げ、終了時に停止する。"""
    project_root = _resolve_project_root()
    repo = RunHistoryRepository(db_path=project_root / "data" / "run_history.db")

    # Phase 1.5b: 起動時に異常終了 run を failed に倒し、古いログを purge する。
    # ⚠ run を走らせるのは full instance だけ。readonly が単独で再起動したときに full の
    # 実行中 run を failed に倒さないよう、full でだけ行う (2026-09-26)
    if not READ_ONLY_FLAG:
        recovered = repo.fail_dangling_runs()
        if recovered > 0:
            _log.warning("recovered_dangling_runs", count=recovered)
        dangling_jobs = repo.fail_dangling_job_runs()
        if dangling_jobs > 0:
            _log.warning("recovered_dangling_job_runs", count=dangling_jobs)
        # 実行時の構成変更 (旗・コード) を記録 (2026-11-20、11-19 監査 P1-5)
        from src.ops.runtime_changes import record_at_startup

        record_at_startup(repo, project_root)
    # M10: 判定モデル成果物の出どころと現行割当を起動時に 1 回照合する (起動は止めない)
    try:
        from src.tools.artifact_models import check_live_artifact_mismatches

        unallowed = [m for m in check_live_artifact_mismatches() if m.allowed_until is None]
        if unallowed:
            _log.warning(
                "model_artifact_mismatch",
                count=len(unallowed),
                items=[f"{m.file}:{m.key}({m.built_for}->{m.assigned})" for m in unallowed],
            )
    except Exception as e:  # noqa: BLE001
        _log.warning("model_artifact_check_failed_at_startup", error=type(e).__name__)
    # Phase 0 F3 + Phase 1 K5 (Step B2b: readonly は書込不可のため full instance のみ)
    if not READ_ONLY_FLAG:
        orphans = repo.cleanup_orphan_article_entities()
        if orphans > 0:
            _log.info("cleaned_orphan_entities", count=orphans)
        try:
            from src.tools.kev_client import refresh_kev_catalog

            kev_n = refresh_kev_catalog()
            _log.info("kev_catalog_ready", count=kev_n)
        except Exception as e:  # noqa: BLE001
            _log.warning("kev_refresh_failed_at_startup", error=str(e))
        try:
            from src.tools.nvd_client import refresh_cvss

            nvd_n = refresh_cvss(
                repo.recent_cve_values(days=14, limit=100),
                max_fetch=8,
                deadline_seconds=12.0,
            )
            if nvd_n:
                _log.info("nvd_cvss_warmed", fetched=nvd_n)
        except Exception as e:  # noqa: BLE001
            _log.warning("nvd_warm_failed_at_startup", error=str(e))
        purged_dedup = repo.purge_old_dedup_entries(days=DEDUP_RETENTION_DAYS)
        if purged_dedup > 0:
            _log.info("purged_old_dedup", count=purged_dedup)
        _maybe_vacuum(repo, project_root / "data" / ".last_vacuum")

    runner = PipelineRunner(repo=repo)
    file_editor = FileEditor(project_root=project_root)

    # HO-05: full instance 起動時に .env の CLAUDE_CODE_OAUTH_TOKEN を bridge 共有ファイルへ同期
    if not READ_ONLY_FLAG:
        try:
            from src.tools.claude_token_file import sync_token_file
            from src.ui.services.env_editor import parse_env

            env_file = project_root / ".env"
            token_val = (
                parse_env(env_file.read_text(encoding="utf-8")).get("CLAUDE_CODE_OAUTH_TOKEN", "")
                if env_file.is_file()
                else ""
            )
            sync_token_file(token_val, path=project_root / "data" / "claude-bridge" / "oauth_token")
        except Exception as e:  # noqa: BLE001 — 同期失敗でアプリ起動は止めない
            _log.warning("claude_token_file_startup_sync_failed", error=str(e))

    # 運用 config の DB store seed (full instance のみ、未投入の key を yaml seed から取り込む)。
    # 以後 DB が正 (UI 編集は DB に版保存、git は触らない)。
    # FL-12: marker があるのに app_config_versions が 0 行なら DB 消失とみなし、
    # seed とスケジューラを止めて ops に 1 回通知する (UI だけは復元確認用に起動)。
    config_lost = False
    if not READ_ONLY_FLAG:
        from src.storage.seed_guard import MARKER as _SEED_MARKER
        from src.storage.seed_guard import config_was_lost, write_marker

        config_lost = config_was_lost(project_root, db_path=repo.db_path)
        if config_lost:
            _log.error(
                "config_lost_scheduler_stopped",
                marker=str(project_root / _SEED_MARKER),
            )
            from src.ui.services.ops_notify import post_ops_message

            await post_ops_message(
                title="設定 DB 消失を検知しスケジューラを停止しました",
                body=(
                    f"{_SEED_MARKER} が存在するのに app_config_versions が 0 行です。"
                    "旧 seed による誤配信を防ぐため seed とスケジューラを停止しました。"
                    "scripts/restore_db.sh で復元するか、意図した再初期化なら "
                    "CONFIG_SEED_ALLOW_EMPTY=1 を設定して再起動してください。"
                ),
                importance="high",
                repo=repo,
            )
        else:
            try:
                from src.cti.ci_operator_roster import seed_operators_if_absent
                from src.cti.router import seed_source_quality_if_absent
                from src.cti.routing_rules import seed_routing_rules_if_absent
                from src.pir.integration import seed_pir_if_absent
                from src.prompts.rubric_store import seed_rubric_if_absent
                from src.scheduler.job_registry import seed_jobs_if_absent
                from src.sources.source_store import (
                    seed_all_if_absent as seed_sources_if_absent,
                )
                from src.tools.channel_registry import seed_channels_if_absent
                from src.tools.model_tiers import seed_model_tiers_if_absent
                from src.tools.product_routing import seed_product_routing_if_absent

                if seed_jobs_if_absent():
                    _log.info("job_schedules_seeded_from_defaults")
                if seed_channels_if_absent():
                    _log.info("channels_seeded_from_builtin")
                if seed_operators_if_absent():
                    _log.info("jp_ci_operators_seeded_from_builtin")
                if seed_product_routing_if_absent():
                    _log.info("product_routing_seeded_from_builtin")
                # モデルティア割当を BUILTIN 既定から初回 seed。以後 DB が正。
                if seed_model_tiers_if_absent():
                    _log.info("model_tiers_seeded_from_builtin")
                await _warn_missing_resident_models()
                if seed_routing_rules_if_absent():
                    _log.info("routing_rules_seeded_from_yaml")
                if seed_source_quality_if_absent():
                    _log.info("source_quality_seeded_from_yaml")
                if seed_pir_if_absent():
                    _log.info("pir_seeded_from_yaml")
                if seed_rubric_if_absent():
                    _log.info("summarizer_rubric_seeded_from_yaml")
                # 層分けの一般化 (2026-08-20): block 方式のプロンプトはレジストリから一括 seed
                from src.prompts.prompt_store import seed_prompt_if_absent
                from src.prompts.registry import all_specs

                for prompt_spec in all_specs():
                    if prompt_spec.kind in ("block", "python_block") and seed_prompt_if_absent(
                        prompt_spec
                    ):
                        _log.info("prompt_rubric_seeded_from_yaml", prompt=prompt_spec.prompt_id)
                sources_seeded = seed_sources_if_absent()
                if any(sources_seeded.values()):
                    _log.info("sources_seeded_from_yaml", seeded=sources_seeded)
                write_marker(project_root, db_path=repo.db_path)
            except Exception as e:  # noqa: BLE001
                _log.warning("operational_config_seed_at_startup_failed", error=str(e))

    async def run_named_pipeline(
        pipeline_name: str,
        *,
        manual: bool = False,
        trigger: TriggerSource = "manual",
        deadline: float | None = None,
        on_skip: Callable[[str], None] | None = None,
        scheduled_for: datetime | None = None,
    ) -> int | None:
        """APScheduler から呼ばれるコールバック。返り値 = run_id (抑止 / 起動失敗は None)。

        ``manual=True`` は手動実行 (ジョブ画面の「今すぐ実行」・自動復旧)。重い処理帯の
        収集抑止を受けず、run の起動元を ``trigger`` (manual / recovery) として残す。

        Phase 5A fix: 即時実行 UI と同じ subprocess 経路 (``start_subprocess_run``)
        を使う。これにより stdout が ``run_logs`` に逐次永続化され、ダッシュボード
        / 履歴の articles テーブルにも 1 ブリーフィング = 1 行が書き込まれる。
        以前は in-process の ``runner.run()`` を使っていたため、scheduler 経由の
        実行は run_logs / articles のいずれも空のままだった。
        """
        from src.ui.services.pipeline_runner import PipelineBusyError

        # 動的収集抑止 guard (2026-07-07): 収集ジョブ (rss/web-scraper) の発火が active な
        # heavy ジョブの run 区間に被る時だけ、その発火を止める。固定の夜間解析帯を廃し、
        # 実 heavy スケジュール + 想定処理時間から精密に判定 (隙間では収集は走る)。
        # 手動実行は抑止しない (2026-09-26: 従来は手動も同じ関数を通り、重い帯では黙って何も
        # 起きなかった — 「今すぐ実行が効かない」の一因)。
        if not manual:
            from src.ops.maintenance_pause import active_pause

            if active_pause() is not None:
                _log.info("pipeline_skipped_maintenance", pipeline=pipeline_name)
                if on_skip is not None:
                    on_skip("maintenance")
                return None
        if not manual and _collection_suppressed_now(pipeline_name):
            _log.info("collection_suppressed_heavy_overlap", pipeline=pipeline_name)
            if on_skip is not None:
                on_skip("suppressed")
            return None
        try:
            return await runner.start_subprocess_run(
                triggered_by=trigger if manual else "scheduler",
                dry_run=False,
                pipeline_name=pipeline_name,
                deadline=deadline,
                scheduled_for=scheduled_for,
            )
        except PipelineBusyError:
            _log.info("scheduled_run_skipped_busy", pipeline=pipeline_name)
            if on_skip is not None:
                on_skip("busy")
            return None
        except Exception as e:  # noqa: BLE001
            _log.error("scheduled_run_failed", pipeline=pipeline_name, error=str(e))
            if on_skip is not None:
                on_skip("start_failed")
            return None

    # config/pipelines.yaml の pipelines[].schedule から自動起動 job を構築する
    # Phase Diamond verify-mobile fix: READ_ONLY=1 instance では scheduler を起動しない。
    # 両 instance で scheduler が走ると毎 cron で同 pipeline が 2 並行起動 → timeout。
    scheduler: BriefingScheduler | None = None
    if not READ_ONLY_FLAG and not config_lost:

        def _record_scheduler_skip(jid: str, reason: str) -> None:
            from src.scheduler.job_outcome import JobOutcome, legacy_status

            out = JobOutcome("skipped", reason=reason)
            with contextlib.suppress(Exception):
                repo.record_job_run(
                    jid,
                    status=legacy_status(out),
                    detail=f"skipped={reason}",
                    outcome=out,
                )

        scheduled = _collect_scheduled_pipelines()
        if scheduled:
            # 実行枠を run の完了まで持つ (起動だけで戻ると、手動実行と毎時チェーンが同じ
            # pipeline を続けて 2 本走らせ、チェーン側が timeout になった — 2026-09-26 レビュー)
            async def run_pipeline_to_end(
                pipeline_name: str,
                *,
                manual: bool = False,
                trigger: TriggerSource = "manual",
                scheduled_for: datetime | None = None,
            ) -> None:
                run_id = await run_named_pipeline(
                    pipeline_name,
                    manual=manual,
                    trigger=trigger,
                    scheduled_for=scheduled_for,
                )
                if run_id is not None:
                    await wait_for_run(repo, run_id)

            scheduler = BriefingScheduler.from_pipelines(
                run_pipeline_to_end, scheduled, on_skip=_record_scheduler_skip
            )
        else:
            # 後方互換: schedule 設定が無ければ daily-briefing のみ既定で起動
            async def legacy_run() -> None:
                await run_named_pipeline("daily-briefing")

            scheduler = BriefingScheduler(legacy_run, on_skip=_record_scheduler_skip)

        # Phase 5R: 独立 watcher は config/pipelines.yaml の web_scraper source として
        # 主パイプラインに合流済 (project-zero / lac-watch pipeline)。

        # 統一ジョブ制御 (2026-07-06): bespoke ジョブ (K2) と reactive の schedule/enabled を
        # job_registry (DB SSoT) から読む。callable はコード所有 (user 定義不可 = 安全)、
        # schedule のみ registry (UI 編集可・再起動維持)。[[operational_config_db]] と同型。
        from src.scheduler.job_registry import apply_job_registry, load_jobs

        _register_bespoke_jobs(
            scheduler,
            repo,
            run_pipeline=run_named_pipeline,
            cancel_run=lambda rid: runner.cancel_run(rid, reason="chain step timeout"),
        )

        scheduler.start()

        # 起動時 registry overlay: pipeline の schedule override 反映 + 無効 job を pause。
        try:
            apply_job_registry(scheduler, load_jobs())
        except Exception as e:  # noqa: BLE001
            _log.warning("job_registry_apply_at_startup_failed", error=str(e))
    elif config_lost:
        _log.warning("scheduler_skipped_config_lost")
    else:
        _log.info("scheduler_skipped_read_only_mode")

    app.state.project_root = project_root
    app.state.repo = repo
    app.state.runner = runner
    app.state.scheduler = scheduler
    app.state.file_editor = file_editor

    # 脅威アクター snapshot / 評価 cache の warmup (起動直後の初回表示 ~5s を吸収)。
    # daemon thread で非同期に走らせ、失敗しても起動は続行する (次のリクエストが
    # 通常経路で計算する)。tests (TestClient 起動) では dev DB を触らないよう skip。
    if not env.flag("PYTEST_CURRENT_TEST"):

        def _warmup_threat_caches() -> None:
            try:
                from src.ui.services.actor_threat import fetch_mission_threat_assessments
                from src.ui.services.threat_operations import fetch_threat_operations_snapshot

                fetch_threat_operations_snapshot(lookback_days=30)
                fetch_mission_threat_assessments()
                _log.info("threat_snapshot_warmup_done")
            except Exception as e:  # noqa: BLE001
                _log.warning("threat_snapshot_warmup_failed", error=str(e))

        threading.Thread(
            target=_warmup_threat_caches, name="threat-snapshot-warmup", daemon=True
        ).start()

        def _warmup_pir_caches() -> None:
            try:
                from src.ui.api.pir import warm_pir_caches

                warm_pir_caches()
                _log.info("pir_list_warmup_done")
            except Exception as e:  # noqa: BLE001
                _log.warning("pir_list_warmup_failed", error=str(e))

        threading.Thread(target=_warmup_pir_caches, name="pir-list-warmup", daemon=True).start()

    # ダッシュボード overview と注目すべき脆弱性の温め (既定の窓 7 日)。
    # 起動を遅らせず、失敗しても起動は続く。READ_ONLY でも読み取りだけの計算なので行う。
    if not env.flag("PYTEST_CURRENT_TEST"):
        from src.ui.api.vulnerabilities import warm_notable_vulnerabilities
        from src.ui.services.overview_cache import overview_cache

        threading.Thread(
            target=overview_cache.warm, args=(7,), name="overview-warmup", daemon=True
        ).start()
        threading.Thread(
            target=warm_notable_vulnerabilities, name="notable-vuln-warmup", daemon=True
        ).start()

        def _warmup_secondary_pages() -> None:
            from src.ui.api.flow import get_flow
            from src.ui.api.geo import get_cyber_map
            from src.ui.api.jp_ci_board import get_jp_ci_board
            from src.ui.api.v1 import get_pmesii, get_situation, get_situation_nations

            warmups: tuple[tuple[str, Callable[[], object]], ...] = (
                ("situation_nations", lambda: get_situation_nations(time="90")),
                ("situation", lambda: get_situation(nation="", time="90")),
                ("jp_ci_board", lambda: get_jp_ci_board(days=30)),
                (
                    "geo_cyber_map",
                    lambda: get_cyber_map(
                        days=30,
                        threat_class="all",
                        source_status="all",
                        min_importance="all",
                        pmesii="all",
                        time_basis="report",
                    ),
                ),
                ("pmesii", lambda: get_pmesii(time="30", axis="")),
                ("flow", lambda: get_flow(days=7)),
            )
            for label, fn in warmups:
                try:
                    fn()
                except Exception as e:  # noqa: BLE001
                    _log.warning("ui_swr_warmup_failed", target=label, error=str(e))
            _log.info("ui_swr_warmup_done")

        threading.Thread(target=_warmup_secondary_pages, name="ui-swr-warmup", daemon=True).start()

    _log.info("ui_app_started", project_root=str(project_root))
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown()
        await runner.shutdown()
        _log.info("ui_app_shutdown")


READ_ONLY_FLAG = env.flag("READ_ONLY", "0").strip() in ("1", "true", "yes", "on")


def _js_bool(value: bool) -> str:
    """SPA seed 用の JS リテラル (index.html への埋め込みに使う)。"""
    return "true" if value else "false"


class _SelectiveGZipMiddleware(GZipMiddleware):
    """SSE (text/event-stream) を除外した GZip 圧縮。

    gzip は内部バッファを持つため SSE (live log の /stream) はイベント到達が遅延しうる。
    /stream で終わるパスのみ素通しし、他は圧縮する (daily-briefs 等の大きな JSON が
    トンネル越しで数 MB → 数百 KB になる。2026-07-31 ブリーフ表示遅延対応)。
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") == "http" and str(scope.get("path", "")).endswith("/stream"):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


# HO-18: full instance (書き込み可能) への Host ヘッダ許可一覧。
# OrbStack の host.docker.internal 経由で他コンテナから 8001 に到達するのを弾く。
FULL_ALLOWED_HOSTS: tuple[str, ...] = ("127.0.0.1", "localhost", "kuebiko", "testserver")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Kuebiko",
        description="久延毘古 — CTI ブリーフィングを生成・配信する個人運用パイプライン",
        version="0.2.0",
        docs_url=None,  # /docs を露出しない (内部 API は管理画面経由)
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    # Phase Diamond verify-mobile: READ_ONLY=1 のとき write 全 block。
    # 2026-08-01: Cloudflare Access が設定済みなら Tier1 (認証済み) 層を有効化し、
    # 運用系 read API の閲覧とジョブ即時実行だけを認証済み利用者に解放する。
    access_config = load_access_config()
    if READ_ONLY_FLAG:
        verifier = AccessVerifier(access_config) if access_config else None
        app.middleware("http")(build_read_only_middleware(verifier))
        _log.info("read_only_mode_enabled", auth_available=verifier is not None)
    app.include_router(build_auth_router(access_config))

    # 応答圧縮 (SSE を除く)。トンネル越し (kuebiko.example) の大きな JSON 転送を数分の一にする。
    app.add_middleware(_SelectiveGZipMiddleware, minimum_size=1024)
    install_security_middlewares(app, READ_ONLY_FLAG, FULL_ALLOWED_HOSTS)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # コンテナ liveness probe (docker-compose healthcheck が叩く軽量エンドポイント)。
    # readiness (/api/v1/health-status = Ollama/Discord/IMAP の live プローブ) とは分離し、
    # ここは「プロセスが応答するか」だけを即時 200 で返す (外部 I/O なし)。重い readiness を
    # healthcheck に使うと flaky 化し、depends_on:service_healthy の起動を不当にブロックする。
    @app.get("/api/health")
    async def liveness() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(dashboard_router.router)
    app.include_router(history_router.router)
    app.include_router(runs_router.router)
    app.include_router(prompts_router.router)
    app.include_router(config_router.router)
    app.include_router(schedule_router.router)
    app.include_router(subscriptions_router.router)
    app.include_router(intel_graph_router.router)
    app.include_router(health_router.router)

    # Phase React: JSON API (v1) + WebSocket for SPA
    # Phase F: 旧 feeds/watchers/scrapers router 削除、 sources_api に統一
    from src.ui.api.actor_history import actor_history_api
    from src.ui.api.article_ops import article_ops_api
    from src.ui.api.articles_feed import articles_feed_api
    from src.ui.api.assistant import assistant_api
    from src.ui.api.channels import channels_api
    from src.ui.api.config_history import config_history_api
    from src.ui.api.dashboard_layout import dashboard_layout_api
    from src.ui.api.db_pool import db_pool_api
    from src.ui.api.deep_dives import deep_dives_api
    from src.ui.api.eventnews import eventnews_api
    from src.ui.api.flow import flow_api
    from src.ui.api.geo import geo_api
    from src.ui.api.grok_mail import grok_mail_api
    from src.ui.api.grok_session import grok_session_api
    from src.ui.api.grok_tasks import grok_tasks_api
    from src.ui.api.health_findings import health_findings_api
    from src.ui.api.jobs import jobs_api
    from src.ui.api.jp_ci_board import jp_ci_board_api
    from src.ui.api.jp_ci_operators import jp_ci_operators_api
    from src.ui.api.match_lists import match_lists_api
    from src.ui.api.model_tiers import model_tiers_api
    from src.ui.api.news_views import news_views_api
    from src.ui.api.notes import notes_api
    from src.ui.api.pages import pages_api
    from src.ui.api.pir import pir_api
    from src.ui.api.product_routing import product_routing_api
    from src.ui.api.prompt_blocks import prompt_blocks_api
    from src.ui.api.prompt_rubric import prompt_rubric_api
    from src.ui.api.public_news import public_news_api
    from src.ui.api.questions import questions_api
    from src.ui.api.routing_rules import routing_rules_api
    from src.ui.api.runs import dash_api, runs_api
    from src.ui.api.situations import situations_api
    from src.ui.api.sources import sources_api
    from src.ui.api.spotlight import spotlight_api
    from src.ui.api.v1 import api as api_v1
    from src.ui.api.vocabularies import vocabularies_api
    from src.ui.ws.realtime import ws_router

    app.include_router(api_v1)
    app.include_router(assistant_api)
    app.include_router(db_pool_api)
    app.include_router(public_news_api)
    app.include_router(runs_api)
    app.include_router(dash_api)
    app.include_router(pages_api)
    app.include_router(prompt_rubric_api)
    app.include_router(prompt_blocks_api)
    app.include_router(pir_api)
    app.include_router(health_findings_api)
    app.include_router(jobs_api)
    app.include_router(routing_rules_api)
    app.include_router(channels_api)
    app.include_router(grok_mail_api)
    app.include_router(grok_session_api)
    app.include_router(grok_tasks_api)
    app.include_router(product_routing_api)
    app.include_router(model_tiers_api)
    app.include_router(jp_ci_board_api)
    app.include_router(questions_api)
    app.include_router(jp_ci_operators_api)
    app.include_router(config_history_api)
    app.include_router(match_lists_api)
    app.include_router(news_views_api)
    app.include_router(flow_api)
    app.include_router(geo_api)
    app.include_router(spotlight_api)
    app.include_router(situations_api)
    # 週次深掘りの閲覧 (GET のみ。匿名の公開面には出さない = read_only_policy の許可リスト外)
    app.include_router(deep_dives_api)
    app.include_router(actor_history_api)
    # 事象単位ニュース。GET のみで readonly でもそのまま動く。
    # 公開サイト向け endpoint は /api/v1/public/news で PUBLIC_GET_ALLOWLIST に登録済。
    # /api/v1/eventnews 自体は allowlist 外 (default-deny、認証済み Tier1 / ローカル向け)。
    app.include_router(eventnews_api)
    app.include_router(sources_api)
    app.include_router(dashboard_layout_api)
    from src.ui.api.vulnerabilities import vulnerabilities_api

    app.include_router(vulnerabilities_api)  # 閲覧系 (Tier0)
    # article_ops は articles_feed より先に登録する:
    # articles_feed の GET /articles/{article_id:path} が貪欲 match するため、
    # 後に登録すると /articles/{id}/stix が detail 扱いで 404 になる。
    app.include_router(article_ops_api)
    app.include_router(articles_feed_api)
    app.include_router(notes_api)
    app.include_router(vocabularies_api)
    if not READ_ONLY_FLAG:
        app.include_router(ws_router)

    # React SPA built artifact (frontend/dist) を /app 配下で serve。
    # client-side routing (pathname-based) のため、/app/* の任意 path で
    # index.html を返す fallback を追加 (deep link / refresh 対応)。
    frontend_dist = Path("frontend/dist")
    if frontend_dist.exists():
        # static assets (/app/assets/*) は StaticFiles で正確に
        app.mount(
            "/app/assets",
            StaticFiles(directory=str(frontend_dist / "assets")),
            name="react-assets",
        )
        # PWA 資産 (manifest / アイコン) は frontend/public/pwa/ → dist/pwa/ に素通しで
        # 入る。下の SPA fallback が /app/* を全部 index.html にしてしまうため、
        # ここで先に mount しないと manifest が HTML として配られて parse 失敗する。
        # 古い dist (pwa/ を含まないビルド) でも起動が落ちないよう存在を確認する。
        pwa_dir = frontend_dist / "pwa"
        if pwa_dir.is_dir():
            app.mount(
                "/app/pwa",
                StaticFiles(directory=str(pwa_dir)),
                name="pwa-assets",
            )
        # その他の /app/* path はすべて React SPA index.html を返す
        index_path = frontend_dist / "index.html"

        @app.get("/app")
        @app.get("/app/")
        @app.get("/app/{path:path}")
        async def react_spa_fallback(request: Request, path: str = "") -> Response:
            # Step B4 (3C): デプロイ直後の旧ハッシュ chunk (/app/assets/*) が欠如した際に
            # index.html (MIME text/html) を返すと白画面になるため HTTP 404 を明示返却する。
            if path == "assets" or path.startswith("assets/"):
                return Response(status_code=404)
            # index.html は必ず再検証させる (2026-07-29): Cache-Control 無しだとブラウザが
            # ヒューリスティックキャッシュで古い index.html を保持し、デプロイで bundle 名が
            # 変わっても古い (消えた) /app/assets/*.js を参照して 404 → 画面が開けなくなる。
            # ハッシュ付き assets は StaticFiles が長期キャッシュ可、index.html だけ no-cache。
            #
            # runtime flag を初回ペイント前に seed する (2026-07-31 サイドバー flash 根治):
            # useRuntimeFlags の CSR fetch 完了前に誤ったメニューが一瞬描画されるのを、
            # bundle 実行前の inline script で防ぐ。認証状態も同じ理由で seed する
            # (2026-08-01)。デプロイで index.html を差し替えるため毎回読み直す。
            from src.ui.api.pages import _public_site_origin

            authenticated, auth_available = request_auth_state(request)
            seed = ";".join(
                [
                    f"window.__READ_ONLY__={_js_bool(READ_ONLY_FLAG)}",
                    f"window.__AUTHENTICATED__={_js_bool(authenticated)}",
                    f"window.__AUTH_AVAILABLE__={_js_bool(auth_available)}",
                    # 公開版のオリジン (2026-10-08、未ログインの入口の案内用)。https の形に
                    # 限って検証済みの値を JSON 文字列で埋める
                    f"window.__PUBLIC_SITE_ORIGIN__={json.dumps(_public_site_origin())}",
                ]
            )
            nonce = str(getattr(request.state, "csp_nonce", "") or "")
            nonce_attr = f' nonce="{nonce}"' if nonce else ""
            raw_html = index_path.read_text(encoding="utf-8")
            if nonce_attr:
                if "<script data-kuebiko-theme>" in raw_html:
                    raw_html = raw_html.replace(
                        "<script data-kuebiko-theme>",
                        f"<script{nonce_attr} data-kuebiko-theme>",
                        1,
                    )
                else:
                    raw_html = raw_html.replace("<script>", f"<script{nonce_attr}>", 1)
            html = raw_html.replace(
                "<head>",
                f"<head><script{nonce_attr}>{seed};</script>",
                1,
            )
            cache_ctrl = "no-store" if nonce else "no-cache"
            return HTMLResponse(html, headers={"Cache-Control": cache_ctrl})

    @app.exception_handler(404)
    async def not_found(request: Request, exc: object) -> HTMLResponse:  # noqa: ARG001
        return HTMLResponse(
            "<h1>404</h1><p><a href='/'>ダッシュボードに戻る</a></p>",
            status_code=404,
        )

    return app


app = create_app()
