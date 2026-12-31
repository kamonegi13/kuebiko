#!/usr/bin/env python3
"""期限付きで本番ジョブを一時停止・復帰する (M4 / HO-03; pstop.py の後継)。

標準ライブラリのみ。macOS の ``/usr/bin/python3`` (3.9+) で動作する。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gpu_window_common import DEFAULT_API, JST, api_busy_jobs, http_json  # noqa: E402

MAX_MINUTES_LIMIT = 240
WINDOW_BUFFER_MINUTES = 30
IDLE_POLL_S = 30.0
IDLE_TIMEOUT_S = 1800.0
RESTORE_RETRIES = 3

EXIT_OK = 0
EXIT_ERROR = 2
EXIT_BUSY = 3
EXIT_ALREADY_PAUSED = 4
EXIT_RESTORE_FAILED = 5
EXIT_WINDOW_REFUSED = 6

NON_EXEMPT_PIPELINES = frozenset({"morning-brief", "evening-brief"})

Toggle = Callable[[str, bool, bool], None]


@dataclass(frozen=True)
class PlanItem:
    job_id: str
    action: str  # stop | skip
    reason: str
    critical: bool = False


def restore_order(stopped: Sequence[str]) -> List[str]:
    return list(reversed(stopped))


def manual_restore_commands(to_restore: Sequence[str], api: str) -> List[str]:
    return [
        f"curl -s -X POST {api}/api/v1/jobs/{j}/toggle -H 'Content-Type: application/json'"
        " -d '{\"enabled\": true}'"
        for j in to_restore
    ]


def is_not_found(exc: BaseException) -> bool:
    return isinstance(exc, urllib.error.HTTPError) and exc.code == 404


def is_batch_unsupported(exc: BaseException) -> bool:
    return isinstance(exc, urllib.error.HTTPError) and exc.code in (404, 405)


BatchToggle = Callable[[Dict[str, bool], bool, str], None]


def make_batch_toggle(api: str) -> BatchToggle:
    def batch_toggle(jobs: Dict[str, bool], confirm: bool, note: str) -> None:
        http_json(
            "POST",
            f"{api}/api/v1/jobs/batch-toggle",
            {"jobs": jobs, "confirm": confirm, "note": note},
        )

    return batch_toggle


def make_toggle(api: str) -> Toggle:
    def toggle(job_id: str, enabled: bool, confirm: bool) -> None:
        body: Dict[str, Any] = {"enabled": enabled}
        if confirm:
            body["confirm"] = True
        http_json("POST", f"{api}/api/v1/jobs/{job_id}/toggle", body)

    return toggle


def verify_stopped(jobs: Sequence[Dict[str, Any]], stopped: Sequence[str]) -> List[str]:
    by_id = {str(j.get("id")): j for j in jobs}
    return [j for j in stopped if by_id.get(j, {}).get("enabled")]


def _parse_iso(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    try:
        s = str(raw).strip().replace("Z", "+00:00")
        s = re.sub(r"([+-]\d{2})$", r"\1:00", s)
        s = re.sub(r"\.(\d+)", lambda m: "." + m.group(1).ljust(6, "0")[:6], s)
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def find_conflicting_pipelines(
    jobs: Sequence[Dict[str, Any]],
    now: datetime,
    max_minutes: int,
    allow_skip: Set[str],
) -> List[Tuple[str, str]]:
    """Return list of (job_id, next_run_at) that block starting a pause window."""
    now_utc = now.astimezone(timezone.utc)
    horizon = now_utc + timedelta(minutes=max_minutes + WINDOW_BUFFER_MINUTES)
    conflicts: List[Tuple[str, str]] = []
    for j in jobs:
        if not j.get("enabled"):
            continue
        if j.get("kind") != "pipeline":
            continue
        jid = str(j.get("id", ""))
        if jid in allow_skip and jid not in NON_EXEMPT_PIPELINES:
            continue
        nxt = _parse_iso(j.get("next_run_at") or j.get("next_run_time"))
        if nxt is not None and now_utc <= nxt <= horizon:
            conflicts.append((jid, nxt.astimezone(JST).isoformat()))
    return conflicts


def build_plan(jobs: Sequence[Dict[str, Any]]) -> List[PlanItem]:
    """Select all enabled non-reactive top-level jobs, placing job-recovery-watchdog last."""
    items: List[PlanItem] = []
    watchdog_item: Optional[PlanItem] = None
    for j in jobs:
        jid = str(j.get("id", ""))
        if not jid:
            continue
        if not j.get("enabled"):
            items.append(PlanItem(jid, "skip", "disabled"))
            continue
        if j.get("kind") == "reactive":
            items.append(PlanItem(jid, "skip", "reactive"))
            continue
        if j.get("chain_id"):
            items.append(PlanItem(jid, "skip", f"chain_step:{j['chain_id']}"))
            continue
        pi = PlanItem(jid, "stop", "enabled", critical=j.get("protection") == "critical")
        if jid == "job-recovery-watchdog":
            watchdog_item = pi
        else:
            items.append(pi)
    if watchdog_item is not None:
        items.append(watchdog_item)
    return items


def _write_marker_atomic(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_marker(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def marker_is_active(payload: Optional[Dict[str, Any]], now_epoch: int) -> bool:
    if not payload:
        return False
    try:
        since = int(payload["since_epoch"])
        until = int(payload["until_epoch"])
    except (KeyError, TypeError, ValueError):
        return False
    capped = min(until, since + MAX_MINUTES_LIMIT * 60)
    return now_epoch < capped


def _stop_all(
    plan: Sequence[PlanItem],
    toggle: Toggle,
    stopped: List[str],
    on_stopped: Callable[[], None],
    *,
    batch_toggle: Optional[BatchToggle] = None,
    note: str = "prod_pause stop",
) -> None:
    """Record intent to stop in marker BEFORE calling toggle so partial failures still restore."""
    targets = [p for p in plan if p.action == "stop"]
    if not targets:
        return
    if batch_toggle is not None:
        stopped.extend(p.job_id for p in targets)
        on_stopped()
        try:
            batch_toggle(
                {p.job_id: False for p in targets},
                any(p.critical for p in targets),
                note,
            )
            return
        except Exception as exc:
            if not is_batch_unsupported(exc):
                raise
            stopped.clear()
            on_stopped()
    for p in targets:
        stopped.append(p.job_id)
        on_stopped()
        try:
            toggle(p.job_id, False, p.critical)
        except Exception as exc:
            if not is_not_found(exc):
                raise
            stopped.remove(p.job_id)
            on_stopped()


def restore_all(
    stopped: Sequence[str],
    toggle: Toggle,
    sleep: Callable[[float], None] = time.sleep,
    retries: int = RESTORE_RETRIES,
    *,
    batch_toggle: Optional[BatchToggle] = None,
    note: str = "prod_pause restore",
) -> List[str]:
    """Restore jobs in reverse order. Returns list of job IDs that failed to restore."""
    ordered = restore_order(stopped)
    if not ordered:
        return []
    if batch_toggle is not None:
        try:
            batch_toggle({jid: True for jid in ordered}, False, note)
            return []
        except Exception as exc:
            if not is_batch_unsupported(exc):
                print(
                    f"[pause_jobs] batch restore failed ({exc}); falling back to per-job",
                    file=sys.stderr,
                )
    failed: List[str] = []
    for jid in ordered:
        for attempt in range(retries):
            try:
                toggle(jid, True, False)
                break
            except Exception as exc:
                if is_not_found(exc):
                    break
                print(
                    f"[pause_jobs] restore failed {jid} ({attempt + 1}/{retries}): {exc}",
                    file=sys.stderr,
                )
                if attempt + 1 == retries:
                    failed.append(jid)
                else:
                    sleep(2.0)
    return failed


def _notify_restore_failure(env_file: Path, failed: Sequence[str]) -> None:
    if not env_file.is_file():
        return
    url = ""
    try:
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s.startswith("DISCORD_WEBHOOK_OPS="):
                url = s.split("=", 1)[1].strip().strip("'\"")
                break
    except OSError:
        return
    if not url:
        return
    msg = f"kuebiko ホスト監視: prod_pause 復帰失敗 ({', '.join(failed)})"
    req = urllib.request.Request(
        url,
        data=json.dumps({"content": msg}, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "kuebiko-pause-jobs/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception:
        pass


def cmd_stop(
    *,
    api: str,
    marker: Path,
    max_minutes: int,
    reason: str,
    token: str,
    allow_skip: Set[str],
    dry_run: bool = False,
    idle_timeout: float = IDLE_TIMEOUT_S,
    idle_poll: float = IDLE_POLL_S,
    fetch_jobs_fn: Optional[Callable[[], List[Dict[str, Any]]]] = None,
    toggle_fn: Optional[Toggle] = None,
    now_fn: Optional[Callable[[], datetime]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> int:
    if max_minutes < 1 or max_minutes > MAX_MINUTES_LIMIT:
        print(f"[pause_jobs] max-minutes must be 1..{MAX_MINUTES_LIMIT}", file=sys.stderr)
        return EXIT_ERROR

    now_dt = (now_fn or (lambda: datetime.now(timezone.utc)))()
    now_epoch = int(now_dt.timestamp())

    existing = read_marker(marker)
    if marker_is_active(existing, now_epoch):
        print(f"[pause_jobs] already paused (marker={marker})", file=sys.stderr)
        return EXIT_ALREADY_PAUSED

    fetch_jobs = fetch_jobs_fn or (lambda: list(http_json("GET", f"{api}/api/v1/jobs")["jobs"]))
    toggle = toggle_fn or make_toggle(api)
    batch_toggle: Optional[BatchToggle] = None if toggle_fn is not None else make_batch_toggle(api)

    try:
        jobs = fetch_jobs()
    except Exception as exc:
        print(f"[pause_jobs] API unreachable: {type(exc).__name__}", file=sys.stderr)
        return EXIT_ERROR

    conflicts = find_conflicting_pipelines(jobs, now_dt, max_minutes, allow_skip)
    if conflicts:
        desc = ", ".join(f"{jid}@{ts}" for jid, ts in conflicts)
        print(f"[pause_jobs] refused: pipeline scheduled within window: {desc}", file=sys.stderr)
        return EXIT_WINDOW_REFUSED

    plan = build_plan(jobs)
    if dry_run:
        print(f"[pause_jobs] dry-run ({max_minutes}m, reason={reason}):")
        for p in plan:
            if p.action == "stop":
                mark = " (critical)" if p.critical else ""
                print(f"  stop  {p.job_id}{mark}")
        return EXIT_OK

    stopped: List[str] = []
    until_epoch = now_epoch + max_minutes * 60

    def _save() -> None:
        _write_marker_atomic(
            marker,
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": now_epoch,
                "until_epoch": until_epoch,
                "reason": reason,
                "token": token,
                "stopped_jobs": list(stopped),
            },
        )

    _save()
    try:
        _stop_all(
            plan,
            toggle,
            stopped,
            _save,
            batch_toggle=batch_toggle,
            note=f"prod_pause stop: {reason}",
        )
    except Exception as exc:
        print(f"[pause_jobs] stop failed: {exc}; restoring {stopped}", file=sys.stderr)
        failed = restore_all(
            stopped,
            toggle,
            sleep=sleep_fn,
            batch_toggle=batch_toggle,
            note=f"prod_pause rollback: {reason}",
        )
        if not failed:
            marker.unlink(missing_ok=True)
        else:
            stopped[:] = list(reversed(failed))
            _save()
        return EXIT_ERROR

    try:
        after_jobs = fetch_jobs()
    except Exception as exc:
        print(f"[pause_jobs] verify fetch failed: {exc}; restoring", file=sys.stderr)
        failed = restore_all(stopped, toggle, sleep=sleep_fn)
        if not failed:
            marker.unlink(missing_ok=True)
        return EXIT_ERROR

    still_on = verify_stopped(after_jobs, stopped)
    if still_on:
        print(f"[pause_jobs] failed to stop {still_on}; restoring", file=sys.stderr)
        failed = restore_all(stopped, toggle, sleep=sleep_fn)
        if not failed:
            marker.unlink(missing_ok=True)
        return EXIT_ERROR

    deadline = time.monotonic() + idle_timeout
    cur_jobs = after_jobs
    while True:
        busy = api_busy_jobs(cur_jobs)
        if not busy:
            return EXIT_OK
        if time.monotonic() >= deadline:
            print(f"[pause_jobs] busy jobs did not finish: {busy}; restoring", file=sys.stderr)
            failed = restore_all(stopped, toggle, sleep=sleep_fn)
            if not failed:
                marker.unlink(missing_ok=True)
            return EXIT_BUSY
        sleep_fn(idle_poll)
        try:
            cur_jobs = fetch_jobs()
        except Exception:
            pass


def cmd_restore(
    *,
    api: str,
    marker: Path,
    token: str = "",
    force: bool = False,
    env_file: Optional[Path] = None,
    toggle_fn: Optional[Toggle] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> int:
    payload = read_marker(marker)
    if payload is None:
        return EXIT_OK

    if not force and token and str(payload.get("token", "")) != token:
        # Stale timer from an older pause session -> do nothing
        return EXIT_OK

    stopped = [str(x) for x in (payload.get("stopped_jobs") or [])]
    toggle = toggle_fn or make_toggle(api)
    batch_toggle: Optional[BatchToggle] = None if toggle_fn is not None else make_batch_toggle(api)
    failed = restore_all(
        stopped,
        toggle,
        sleep=sleep_fn,
        batch_toggle=batch_toggle,
        note=f"prod_pause restore: {payload.get('reason', '')}",
    )
    if not failed:
        marker.unlink(missing_ok=True)
        return EXIT_OK

    # Keep un-restored IDs in marker so host_checks can retry later
    payload["stopped_jobs"] = list(reversed(failed))
    _write_marker_atomic(marker, payload)
    print("[pause_jobs] restore failed. Manual commands:", file=sys.stderr)
    for cmd in manual_restore_commands(failed, api):
        print("  " + cmd, file=sys.stderr)
    if env_file is not None:
        _notify_restore_failure(env_file, failed)
    return EXIT_RESTORE_FAILED


def cmd_status(*, marker: Path) -> int:
    payload = read_marker(marker)
    if payload is None:
        print("not paused")
        return EXIT_OK
    now_epoch = int(time.time())
    active = marker_is_active(payload, now_epoch)
    print(json.dumps({**payload, "active": active}, ensure_ascii=False, indent=2))
    return EXIT_OK


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Kuebiko job pause helper (M4)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_stop = sub.add_parser("stop")
    p_stop.add_argument("--api", default=DEFAULT_API)
    p_stop.add_argument("--marker", required=True)
    p_stop.add_argument("--max-minutes", type=int, default=120)
    p_stop.add_argument("--reason", default="")
    p_stop.add_argument("--token", required=True)
    p_stop.add_argument("--allow-skip", action="append", default=[])
    p_stop.add_argument("--dry-run", action="store_true")
    p_stop.add_argument("--idle-timeout", type=float, default=IDLE_TIMEOUT_S)
    p_stop.add_argument("--idle-poll", type=float, default=IDLE_POLL_S)

    p_res = sub.add_parser("restore")
    p_res.add_argument("--api", default=DEFAULT_API)
    p_res.add_argument("--marker", required=True)
    p_res.add_argument("--token", default="")
    p_res.add_argument("--force", action="store_true")
    p_res.add_argument("--env-file", default=None)

    p_st = sub.add_parser("status")
    p_st.add_argument("--marker", required=True)

    args = parser.parse_args(argv)
    if args.cmd == "stop":
        return cmd_stop(
            api=args.api,
            marker=Path(args.marker),
            max_minutes=args.max_minutes,
            reason=args.reason,
            token=args.token,
            allow_skip=set(args.allow_skip),
            dry_run=args.dry_run,
            idle_timeout=args.idle_timeout,
            idle_poll=args.idle_poll,
        )
    if args.cmd == "restore":
        return cmd_restore(
            api=args.api,
            marker=Path(args.marker),
            token=args.token,
            force=args.force,
            env_file=Path(args.env_file) if args.env_file else None,
        )
    return cmd_status(marker=Path(args.marker))


if __name__ == "__main__":
    sys.exit(main())
