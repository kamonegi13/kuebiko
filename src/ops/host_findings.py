"""ホスト側監視 (M4) の状態ファイルを M3 所見 (Finding) へ写像する監視 (HO-03 / M4)。

``host.*`` と ``backup.*`` の通知自体はホスト監視 (``scripts/host_checks.py``) が行うため、
M3 の heartbeat 文面・段上げには含めず、API・運用画面にのみ出す (``finding_render.py`` の規則)。
``webhooks`` は ``src/ops/monitors/webhooks.py`` が単独で ``host.webhook_missing`` を出すため
ここでは扱わない (2 つの監視が同じ key を出すと互いに解消し合う)。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.logging_config import get_logger
from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

DEFAULT_CHECKS_PATH = Path("data/host_watchdog/checks.json")
DEFAULT_PAUSE_PATH = Path("data/maintenance_pause.json")
DEFAULT_BACKUPS_DIR = Path("data/backups")

WATCHDOG_STALE_SECONDS = 30 * 60
MAINTENANCE_LONG_SECONDS = 3 * 3600
REHEARSAL_STALE_SECONDS = 40 * 86400


def _read_json_file(path: Path) -> tuple[dict[str, Any] | None, bool]:
    """(parsed_dict_or_None, unreadable_error) を返す。ファイル不在は (None, False)。"""
    if not path.is_file():
        return None, False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        _log.warning("host_findings_read_failed", path=str(path), error=type(e).__name__)
        return None, True
    if not isinstance(raw, dict):
        return None, True
    return raw, False


def _status_and_detail(checks: dict[str, Any], name: str) -> tuple[str, str]:
    entry = checks.get(name)
    if not isinstance(entry, dict):
        return "", ""
    return str(entry.get("status", "")), str(entry.get("detail", ""))[:160]


def _append_checks_findings(
    out: list[Finding],
    checks: dict[str, Any],
) -> None:
    st, det = _status_and_detail(checks, "ollama")
    if st == "fail":
        out.append(
            Finding(
                key="host.ollama_down",
                severity="critical",
                title="Ollama が応答していない",
                detail={"detail": det} if det else {},
            )
        )

    st, det = _status_and_detail(checks, "ollama_settings")
    if st in ("warn", "fail"):
        out.append(
            Finding(
                key="host.ollama_settings",
                severity="warn",
                title="Ollama の設定が期待値とずれている",
                detail={"detail": det} if det else {},
            )
        )

    st, det = _status_and_detail(checks, "disk")
    if st == "fail":
        out.append(
            Finding(
                key="host.disk_low",
                severity="critical",
                title="ホストの空きディスク容量が危険水準",
                detail={"detail": det} if det else {},
            )
        )
    elif st == "warn":
        out.append(
            Finding(
                key="host.disk_low",
                severity="warn",
                title="ホストの空きディスク容量が低下",
                detail={"detail": det} if det else {},
            )
        )

    st, det = _status_and_detail(checks, "checkout")
    if st in ("warn", "fail"):
        out.append(
            Finding(
                key="host.checkout_drift",
                severity="warn",
                title="本番チェックアウトに未コミットまたはブランチのずれがある",
                detail={"detail": det} if det else {},
            )
        )

    st, det = _status_and_detail(checks, "backup")
    if st == "fail":
        out.append(
            Finding(
                key="backup.failed",
                severity="critical",
                title="DB バックアップが失敗または大幅に古い",
                detail={"detail": det} if det else {},
            )
        )
    elif st == "warn":
        out.append(
            Finding(
                key="backup.stale",
                severity="warn",
                title="DB バックアップが古い",
                detail={"detail": det} if det else {},
            )
        )

    st, det = _status_and_detail(checks, "offsite")
    if st == "fail":
        out.append(
            Finding(
                key="backup.offsite_stale",
                severity="critical",
                title="外部バックアップが大幅に古い",
                detail={"detail": det} if det else {},
            )
        )
    elif st == "warn":
        out.append(
            Finding(
                key="backup.offsite_stale",
                severity="warn",
                title="外部バックアップが古い",
                detail={"detail": det} if det else {},
            )
        )

    st, det = _status_and_detail(checks, "deploy_stamp")
    if st in ("warn", "fail"):
        out.append(
            Finding(
                key="site.deploy_stale",
                severity="warn",
                title="公開サイトの配信スタンプが古い",
                detail={"detail": det} if det else {},
            )
        )


def _append_maintenance_finding(
    out: list[Finding],
    pause_path: Path,
    now_epoch: int,
) -> None:
    doc, unreadable = _read_json_file(pause_path)
    if unreadable or doc is None:
        return
    try:
        since = int(doc.get("since_epoch", 0))
        until = int(doc.get("until_epoch", 0))
    except (TypeError, ValueError):
        return
    if since <= 0 or until <= now_epoch:
        return
    elapsed = now_epoch - since
    if elapsed > MAINTENANCE_LONG_SECONDS:
        out.append(
            Finding(
                key="host.maintenance_long",
                severity="warn",
                title=f"保守停止の印が {elapsed // 3600} 時間以上続いている",
                detail={"hours": round(elapsed / 3600, 1), "mode": str(doc.get("mode", ""))},
            )
        )


def _append_rehearsal_findings(
    out: list[Finding],
    backups_dir: Path,
    now_epoch: int,
) -> None:
    ok_doc, _ = _read_json_file(backups_dir / "rehearsal_ok.json")
    fail_doc, _ = _read_json_file(backups_dir / "rehearsal_fail.json")
    ok_ts = int(ok_doc.get("ts_epoch", 0)) if ok_doc and ok_doc.get("ts_epoch") else 0
    fail_ts = int(fail_doc.get("ts_epoch", 0)) if fail_doc and fail_doc.get("ts_epoch") else 0

    if fail_ts > ok_ts:
        reason = str(fail_doc.get("reason", ""))[:160] if fail_doc else ""
        out.append(
            Finding(
                key="backup.rehearsal_failed",
                severity="critical",
                title="直近の復元訓練が失敗している",
                detail={"reason": reason} if reason else {},
            )
        )

    if ok_ts == 0 and fail_ts == 0 and backups_dir.is_dir():
        out.append(
            Finding(
                key="backup.rehearsal_stale",
                severity="warn",
                title="DB 復元訓練の成功記録 (rehearsal_ok.json) が見つかりません",
                detail={"missing": True},
            )
        )
    elif ok_ts > 0 and (now_epoch - ok_ts) > REHEARSAL_STALE_SECONDS:
        age_days = (now_epoch - ok_ts) // 86400
        out.append(
            Finding(
                key="backup.rehearsal_stale",
                severity="warn",
                title=f"復元訓練の合格から {age_days} 日経過している",
                detail={"age_days": age_days},
            )
        )


def check_host(
    repo: RunHistoryRepository,  # noqa: ARG001 — Monitor インタフェース整合
    now: datetime,
    *,
    checks_path: Path = DEFAULT_CHECKS_PATH,
    pause_path: Path = DEFAULT_PAUSE_PATH,
    backups_dir: Path = DEFAULT_BACKUPS_DIR,
) -> list[Finding] | None:
    """ホスト監視の状態ファイルを読み、M3 所見リストを返す。

    ``checks.json`` が存在するのに読めない (破損/I/O エラー) 場合は ``None`` を返し、
    既存所見を誤って解消しない。
    """
    now_epoch = int(now.astimezone(UTC).timestamp())
    doc, unreadable = _read_json_file(checks_path)
    if unreadable:
        return None

    out: list[Finding] = []
    if doc is None:
        out.append(
            Finding(
                key="host.watchdog_stale",
                severity="warn",
                title="ホスト監視の状態ファイル (checks.json) が未生成",
            )
        )
    else:
        try:
            checked_at = int(doc.get("checked_at_epoch", 0))
        except (TypeError, ValueError):
            return None
        age_s = now_epoch - checked_at
        if checked_at <= 0 or age_s > WATCHDOG_STALE_SECONDS:
            age_min = max(0, age_s // 60)
            out.append(
                Finding(
                    key="host.watchdog_stale",
                    severity="warn",
                    title=f"ホスト監視の更新が {age_min} 分以上止まっている",
                    detail={"age_minutes": age_min},
                )
            )
        checks = doc.get("checks")
        if isinstance(checks, dict):
            _append_checks_findings(out, checks)

    _append_maintenance_finding(out, pause_path, now_epoch)
    _append_rehearsal_findings(out, backups_dir, now_epoch)
    return out
