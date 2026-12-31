"""健全性の所見 (M3) の監視ランナーとレジストリ。

登録された ``Monitor`` を順に実行し、``health_findings`` テーブルへ upsert・自動解消を行う。
監視が例外を投げた場合は既存所見を解消せず、``jobs.monitor_failed:<name>`` を記録する。
監視が ``None`` を返した場合は「確かめられなかった」として既存所見をそのまま維持する。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from src.logging_config import get_logger
from src.ops.findings import Finding, FindingDiff, FindingRecord, Monitor
from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)


def _check_brief(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ui.services.brief_silence import check_brief_silence

    return check_brief_silence(repo, now)  # type: ignore[return-value]


def _check_collect(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.collect import check_collect

    return check_collect(repo, now)


def _check_flags(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.flag_drift import check_flag_findings

    return check_flag_findings(repo, now)


def _check_sources(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.sources import check_sources

    return check_sources(repo, now)


def _check_queue(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.queue import check_queue

    return check_queue(repo, now)


def _check_models(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.models import check_models

    return check_models(repo, now)


def _check_analysis_data(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.analysis_data import check_analysis_data

    return check_analysis_data(repo, now)


def _check_surfaces(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.surfaces import check_surfaces

    return check_surfaces(repo, now)


def _check_jobs(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.jobs import check_jobs

    return check_jobs(repo, now)


def _check_webhooks(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.webhooks import check_webhooks

    return check_webhooks(repo, now)


def _check_host(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.host_findings import check_host

    return check_host(repo, now)


def _check_config_seeds(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.config_seeds import check_config_seeds

    return check_config_seeds(repo, now)


def _check_data_integrity(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.data_integrity import check_data_integrity

    return check_data_integrity(repo, now)


def _check_sameness(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ui.services.sameness_monitor import run_sameness_monitor

    return run_sameness_monitor(repo, now)


def _check_delivery(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.delivery import check_delivery

    return check_delivery(repo, now)


def _check_content_gates(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.content_gates import check_content_gates

    return check_content_gates(repo, now)


def _check_bridge(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ui.services.health import check_bridge_token

    return check_bridge_token(repo, now)


def _check_default_value_share(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.default_value_share import check_default_value_share

    return check_default_value_share(repo, now)


def _check_kb_health(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.kb_health import check_kb_health

    return check_kb_health(repo, now)


def _check_prompt_budget_health(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.prompt_budget import check_prompt_budget_health

    return check_prompt_budget_health(repo, now)


def _check_policy_drift(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.policy_drift import check_policy_drift

    return check_policy_drift(repo, now)


def _check_recall_audit(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.recall_audit import check_recall_audit

    return check_recall_audit(repo, now)


def _check_pir_lifecycle(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.pir_lifecycle import check_pir_lifecycle

    return check_pir_lifecycle(repo, now)


def _check_source_sn(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.source_sn import check_source_sn

    return check_source_sn(repo, now)


def _check_storage_growth(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    from src.ops.monitors.storage_growth import check_storage_growth

    return check_storage_growth(repo, now)


WEBHOOK_MONITOR = Monitor(name="webhooks", check=_check_webhooks)

#: 日次 heartbeat で実行する常設監視のレジストリ (M3)
MONITORS: tuple[Monitor, ...] = (
    Monitor(name="brief", check=_check_brief),
    Monitor(name="collect", check=_check_collect),
    Monitor(name="flags", check=_check_flags),
    Monitor(name="sources", check=_check_sources),
    Monitor(name="queue", check=_check_queue),
    Monitor(name="models", check=_check_models),
    Monitor(name="analysis_data", check=_check_analysis_data),
    Monitor(name="surfaces", check=_check_surfaces),
    Monitor(name="jobs", check=_check_jobs),
    WEBHOOK_MONITOR,
    Monitor(name="host", check=_check_host),
    Monitor(name="config_seeds", check=_check_config_seeds),
    Monitor(name="data_integrity", check=_check_data_integrity),
    Monitor(name="sameness", check=_check_sameness),
    Monitor(name="delivery", check=_check_delivery),
    Monitor(name="content_gates", check=_check_content_gates),
    Monitor(name="bridge", check=_check_bridge),
    Monitor(name="default_value_share", check=_check_default_value_share),
    Monitor(name="kb_health", check=_check_kb_health),
    Monitor(name="prompt_budget_health", check=_check_prompt_budget_health),
    Monitor(name="policy_drift", check=_check_policy_drift),
    Monitor(name="recall_audit", check=_check_recall_audit),
    Monitor(name="pir_lifecycle", check=_check_pir_lifecycle),
    Monitor(name="source_sn", check=_check_source_sn),
    Monitor(name="storage_growth", check=_check_storage_growth),
)


def run_monitors(
    repo: RunHistoryRepository,
    monitors: Sequence[Monitor] | None = None,
    *,
    now: datetime | None = None,
) -> FindingDiff:
    """指定された監視群 (省略時は ``MONITORS``) を実行し、所見テーブルを更新する。"""
    now_dt = datetime.now(UTC) if now is None else now.astimezone(UTC)
    target = MONITORS if monitors is None else monitors

    new_records: list[FindingRecord] = []
    ongoing_records: list[FindingRecord] = []
    resolved_records: list[FindingRecord] = []
    failed_monitors: list[str] = []

    for monitor in target:
        runner_mon = f"_runner:{monitor.name}"
        try:
            findings = monitor.check(repo, now_dt)
        except Exception as e:  # noqa: BLE001 — 1 監視の失敗で他の監視を止めない
            _log.warning("health_monitor_failed", monitor=monitor.name, error=str(e)[:200])
            failed_monitors.append(monitor.name)
            rec, is_new = repo.upsert_finding(
                monitor=runner_mon,
                finding=Finding(
                    key=f"jobs.monitor_failed:{monitor.name}",
                    severity="warn",
                    title=f"監視 {monitor.name} の実行に失敗 ({type(e).__name__})",
                    detail={"error_type": type(e).__name__},
                ),
                now=now_dt,
            )
            (new_records if is_new else ongoing_records).append(rec)
            continue

        if findings is None:
            # 判定保留 (前提未充足・保守停止中など) — 既存所見は解消しない
            continue

        active_keys: set[str] = set()
        for finding in findings:
            active_keys.add(finding.key)
            rec, is_new = repo.upsert_finding(monitor=monitor.name, finding=finding, now=now_dt)
            (new_records if is_new else ongoing_records).append(rec)

        resolved_records.extend(
            repo.resolve_missing_findings(monitor=monitor.name, active_keys=active_keys, now=now_dt)
        )
        # 正常に走れたので前回の monitor_failed があれば解消する
        resolved_records.extend(
            repo.resolve_missing_findings(monitor=runner_mon, active_keys=set(), now=now_dt)
        )

    return FindingDiff(
        new=tuple(new_records),
        ongoing=tuple(ongoing_records),
        resolved=tuple(resolved_records),
        failed_monitors=tuple(failed_monitors),
    )
