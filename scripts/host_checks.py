#!/usr/bin/env python3
"""Host-side operational health checks, notifications, and auto-start (M4 / HO-02 / HO-03).

Standard library only; must run under macOS ``/usr/bin/python3`` (Python 3.9+).
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

MAX_PAUSE_SECONDS = 14400
WAKE_GRACE_SECONDS = 180
COLLECT_AGE_LIMIT_MINUTES = 240
DISK_FAIL_GB = 80.0
DISK_WARN_GB = 150.0
BACKUP_WARN_HOURS = 30.0
BACKUP_FAIL_HOURS = 54.0
OFFSITE_WARN_HOURS = 36.0
OFFSITE_FAIL_HOURS = 96.0
DEPLOY_PUBLIC_WARN_HOURS = 3.0
DEPLOY_MIRROR_WARN_HOURS = 7.0
AUTOSTART_STREAK = 6
AUTOSTART_MAX_PER_HOUR = 3
OLLAMA_RESTART_STREAK = 3
OLLAMA_RESTART_MAX_PER_HOUR = 2
HEALTH_PING_INTERVAL_SECONDS = 55 * 60
LOG_TRIM_INTERVAL_SECONDS = 86400
LOG_MAX_BYTES_AGENT = 20 * 1024 * 1024
LOG_MAX_BYTES_OLLAMA = 100 * 1024 * 1024
LOG_KEEP_BYTES = 5 * 1024 * 1024

# (name, fail_streak_threshold, host_notifies_on_fail)
CHECK_SPEC: Tuple[Tuple[str, int, bool], ...] = (
    ("docker", 3, True),
    ("container_app", 3, True),
    ("container_readonly", 3, True),
    ("container_postgres", 2, True),
    ("container_backup", 3, True),
    ("container_tunnel", 3, False),
    ("container_claude_bridge", 3, False),
    ("app_http", 3, True),
    ("webhooks", 1, True),
    ("collect_age", 2, True),
    ("ollama", 3, True),
    ("ollama_settings", 1, False),
    ("disk", 1, True),
    ("backup", 1, True),
    ("offsite", 1, True),
    ("deploy_stamp", 2, False),
    ("checkout", 3, False),
)

_CONTAINER_SUPPRESSED_BY_MARKER = frozenset(
    {"container_app", "container_readonly", "container_backup", "app_http", "collect_age"}
)


def parse_env_file(path: Path) -> Dict[str, str]:
    """Read KEY=VALUE pairs line by line without executing the file."""
    out: Dict[str, str] = {}
    if not path.is_file():
        return out
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        out[key] = val
    return out


def seconds_since_wake() -> int:
    """Return seconds elapsed since last macOS wake, or a large int if unavailable."""
    if os.environ.get("KUEBIKO_SKIP_WAKE_CHECK") == "1":
        return 99999
    if sys.platform != "darwin":
        return 99999
    try:
        proc = subprocess.run(
            ["sysctl", "-n", "kern.waketime"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        m = re.search(r"sec = (\d+)", proc.stdout or "")
        if m:
            return int(time.time()) - int(m.group(1))
    except Exception:
        return 99999
    return 99999


def read_pause_marker(path: Path, now_epoch: int) -> Tuple[Optional[Dict[str, Any]], bool]:
    """Read maintenance_pause.json. Returns (marker_dict_or_None, unreadable_flag)."""
    if not path.exists():
        return None, False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None, True
        since = int(data["since_epoch"])
        until = int(data["until_epoch"])
        mode = str(data.get("mode", ""))
        if mode not in ("jobs", "container"):
            return None, True
        capped_until = min(until, since + MAX_PAUSE_SECONDS)
        data = dict(data)
        data["effective_until_epoch"] = capped_until
        data["active"] = now_epoch < capped_until
        return data, False
    except Exception:
        return None, True


def _run_cmd(args: List[str], timeout: float = 15.0) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except OSError as exc:
        return 127, "", type(exc).__name__


def _http_get_json(url: str, timeout: float = 10.0) -> Tuple[int, Optional[Any], str]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return int(status), json.loads(raw), ""
            except Exception:
                return int(status), None, "invalid_json"
    except urllib.error.HTTPError as exc:
        return int(exc.code), None, f"HTTPError:{exc.code}"
    except Exception as exc:
        return 0, None, type(exc).__name__


def _parse_iso_epoch(raw: str) -> Optional[int]:
    if not raw:
        return None
    try:
        iso = re.sub(r"([+-]\d{2})$", r"\1:00", raw.strip().replace("Z", "+00:00"))
        iso = re.sub(r"\.(\d+)", lambda m: "." + m.group(1).ljust(6, "0")[:6], iso)
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except Exception:
        return None


def parse_ollama_server_config(
    log_path: Path, expected_ctx: Optional[int] = None
) -> Tuple[str, str]:
    """Inspect top 200 lines of Ollama server.log for msg=\"server config\"."""
    if not log_path.is_file():
        return "unknown", "server_log_missing"
    config_line = ""
    try:
        with log_path.open("r", encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                if idx >= 200:
                    break
                if 'msg="server config"' in line:
                    config_line = line
                    break
    except OSError:
        return "unknown", "server_log_unreadable"

    if not config_line:
        return "unknown", "server_config_not_found"

    issues: List[str] = []
    m_par = re.search(r"OLLAMA_NUM_PARALLEL:(\d+)", config_line)
    if not m_par or int(m_par.group(1)) != 1:
        actual = m_par.group(1) if m_par else "missing"
        issues.append(f"OLLAMA_NUM_PARALLEL={actual} (expected 1)")

    if expected_ctx is not None:
        m_ctx = re.search(r"OLLAMA_CONTEXT_LENGTH:(\d+)", config_line)
        actual_ctx = int(m_ctx.group(1)) if m_ctx else -1
        if actual_ctx != expected_ctx:
            issues.append(f"OLLAMA_CONTEXT_LENGTH={actual_ctx} (expected {expected_ctx})")

    if issues:
        return "warn", "; ".join(issues)
    return "ok", "num_parallel=1"


def _check_disk(repo: Path) -> Tuple[str, str]:
    usage = shutil.disk_usage(repo)
    free_gb = usage.free / float(1024**3)
    if free_gb < DISK_FAIL_GB:
        return "fail", f"free={free_gb:.1f}GB (<{int(DISK_FAIL_GB)}GB)"
    if free_gb < DISK_WARN_GB:
        return "warn", f"free={free_gb:.1f}GB (<{int(DISK_WARN_GB)}GB)"
    return "ok", f"free={free_gb:.1f}GB"


def _check_backup(repo: Path, now_epoch: int) -> Tuple[str, str]:
    bdir = repo / "data" / "backups"
    last_ok_p = bdir / "last_ok.json"
    last_fail_p = bdir / "last_fail.json"
    ok_ts = 0
    fail_ts = 0
    fail_reason = ""
    if last_ok_p.is_file():
        try:
            ok_ts = int(json.loads(last_ok_p.read_text(encoding="utf-8")).get("ts_epoch", 0))
        except Exception:
            ok_ts = 0
    if last_fail_p.is_file():
        try:
            fd = json.loads(last_fail_p.read_text(encoding="utf-8"))
            fail_ts = int(fd.get("ts_epoch", 0))
            fail_reason = str(fd.get("reason", ""))
        except Exception:
            fail_ts = 0
    if fail_ts > ok_ts and fail_ts > 0:
        return "fail", f"last_fail newer than last_ok: {fail_reason}"

    dumps = sorted(bdir.glob("kuebiko_*.dump"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not dumps:
        return "fail", "no kuebiko_*.dump found"
    age_h = (now_epoch - dumps[0].stat().st_mtime) / 3600.0
    if age_h > BACKUP_FAIL_HOURS:
        return "fail", f"latest dump {age_h:.1f}h old (>{int(BACKUP_FAIL_HOURS)}h)"
    if age_h > BACKUP_WARN_HOURS:
        return "warn", f"latest dump {age_h:.1f}h old (>{int(BACKUP_WARN_HOURS)}h)"
    return "ok", f"latest dump {age_h:.1f}h old"


def _check_offsite(
    repo: Path, now_epoch: int, env_map: Optional[Dict[str, str]] = None
) -> Tuple[str, str]:
    req_raw = (env_map or {}).get("OFFSITE_BACKUP_REQUIRED", "").strip().lower()
    if req_raw in ("0", "false", "no", "off"):
        return "ok", "offsite_disabled"
    ok_p = repo / "data" / "offsite_backup_ok.json"
    conf_p = repo / "data" / "offsite.conf"
    if not ok_p.is_file():
        if not conf_p.is_file() and req_raw != "1":
            return "ok", "offsite_not_configured"
        return "fail", "offsite_backup_ok.json missing"
    try:
        ts = int(json.loads(ok_p.read_text(encoding="utf-8")).get("ts_epoch", 0))
    except Exception:
        return "fail", "offsite_backup_ok.json unreadable"
    age_h = (now_epoch - ts) / 3600.0
    if age_h > OFFSITE_FAIL_HOURS:
        return "fail", f"offsite {age_h:.1f}h old (>{int(OFFSITE_FAIL_HOURS)}h)"
    if age_h > OFFSITE_WARN_HOURS:
        return "warn", f"offsite {age_h:.1f}h old (>{int(OFFSITE_WARN_HOURS)}h)"
    return "ok", f"offsite {age_h:.1f}h old"


def _check_deploy_stamp(repo: Path, now_epoch: int) -> Tuple[str, str]:
    data_dir = repo / "data"
    warns: List[str] = []
    found_any = False
    for side, limit_h in (("public", DEPLOY_PUBLIC_WARN_HOURS), ("mirror", DEPLOY_MIRROR_WARN_HOURS)):
        p = data_dir / f"deploy_site_last_ok.{side}.json"
        if not p.is_file():
            continue
        found_any = True
        try:
            ts = int(json.loads(p.read_text(encoding="utf-8")).get("ts_epoch", 0))
            age_h = (now_epoch - ts) / 3600.0
            if age_h > limit_h:
                warns.append(f"{side}={age_h:.1f}h(>{int(limit_h)}h)")
        except Exception:
            warns.append(f"{side}=unreadable")
    if not found_any:
        return "unknown", "no per-side deploy stamps"
    if warns:
        return "warn", ", ".join(warns)
    return "ok", "fresh"


def _check_checkout(repo: Path) -> Tuple[str, str]:
    rc, branch, _ = _run_cmd(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"], timeout=5)
    if rc != 0:
        return "unknown", "git unavailable"
    rc2, dirty, _ = _run_cmd(
        ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"], timeout=5
    )
    issues: List[str] = []
    if branch != "main":
        issues.append(f"branch={branch}")
    if rc2 == 0 and dirty:
        issues.append(f"dirty_files={len(dirty.splitlines())}")
    if issues:
        return "warn", ", ".join(issues)
    return "ok", "main clean"


def trim_log_in_place(path: Path, max_bytes: int, keep_bytes: int) -> bool:
    """Trim ``path`` to its last ``keep_bytes`` in place while preserving its inode."""
    if not path.is_file():
        return False
    try:
        st = path.stat()
        if st.st_size <= max_bytes:
            return False
        with path.open("r+b") as fh:
            seek_pos = max(0, st.st_size - keep_bytes)
            fh.seek(seek_pos)
            tail = fh.read()
            fh.seek(0)
            fh.write(tail)
            fh.truncate(len(tail))
        return True
    except OSError:
        return False


def trim_host_logs(home: Optional[Path] = None) -> int:
    """Trim oversized host agent and Ollama logs in place. Returns count trimmed."""
    base = home or Path.home()
    trimmed = 0
    logs_dir = base / "Library" / "Logs"
    if logs_dir.is_dir():
        for p in sorted(logs_dir.glob("kuebiko-*.log")):
            if trim_log_in_place(p, LOG_MAX_BYTES_AGENT, LOG_KEEP_BYTES):
                trimmed += 1
        cb = logs_dir / "claude-bridge.log"
        if trim_log_in_place(cb, LOG_MAX_BYTES_AGENT, LOG_KEEP_BYTES):
            trimmed += 1
    ollama_log = base / ".ollama" / "logs" / "server.log"
    if trim_log_in_place(ollama_log, LOG_MAX_BYTES_OLLAMA, LOG_KEEP_BYTES):
        trimmed += 1
    return trimmed


def send_health_ping(url: str, timeout: float = 10.0) -> Tuple[bool, str]:
    """Send a plain GET dead-man ping with no body or extra parameters."""
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "kuebiko-host-checks/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, "status", 200)
            return 200 <= int(code) < 300, f"http_{code}"
    except Exception as exc:
        return False, type(exc).__name__


def send_discord_webhook(webhook_url: str, content: str, timeout: float = 10.0) -> Tuple[bool, str]:
    """POST a message to Discord webhook. Never log or return the URL."""
    payload = json.dumps({"content": content}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "kuebiko-host-checks/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, "status", 200)
            return 200 <= int(code) < 300, f"http_{code}"
    except Exception as exc:
        return False, type(exc).__name__


def _load_state(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state_atomic(path: Path, state: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def run_checks(
    repo: Path,
    env_file: Path,
    *,
    dry_run: bool = False,
    now_epoch: Optional[int] = None,
    docker_bin: Optional[str] = None,
    app_url: Optional[str] = None,
    ollama_url: Optional[str] = None,
    ollama_log_path: Optional[Path] = None,
    send_webhook_fn: Optional[Callable[[str, str], Tuple[bool, str]]] = None,
    ping_fn: Optional[Callable[[str], Tuple[bool, str]]] = None,
    ollama_restart_fn: Optional[Callable[[], Tuple[int, str]]] = None,
) -> Dict[str, Any]:
    """Run all host checks, update checks.json, notify, and auto-start as needed."""
    now = int(time.time()) if now_epoch is None else int(now_epoch)
    docker = docker_bin or os.environ.get("KUEBIKO_DOCKER_BIN") or "docker"
    app_base = (app_url or os.environ.get("KUEBIKO_APP_URL") or "http://127.0.0.1:8001").rstrip("/")
    ollama_base = (
        ollama_url or os.environ.get("KUEBIKO_OLLAMA_URL") or "http://127.0.0.1:11434"
    ).rstrip("/")
    env_map = parse_env_file(env_file)
    webhook_url = env_map.get("DISCORD_WEBHOOK_OPS", "").strip()
    health_ping_url = env_map.get("HEALTH_PING_URL", "").strip()
    sender = send_webhook_fn or (lambda u, c: send_discord_webhook(u, c))
    pinger = ping_fn or send_health_ping
    restart_ollama = ollama_restart_fn or (
        lambda: (_run_cmd(["open", "-g", "-a", "Ollama"], timeout=15)[0], "")
    )

    watchdog_dir = repo / "data" / "host_watchdog"
    checks_path = watchdog_dir / "checks.json"
    marker_path = repo / "data" / "maintenance_pause.json"
    enabled_flag = watchdog_dir / ".orbstack_watchdog_enabled"

    prev_state = _load_state(checks_path)
    prev_checks: Dict[str, Dict[str, Any]] = dict(prev_state.get("checks") or {})

    marker, marker_unreadable = read_pause_marker(marker_path, now)
    container_marker_active = bool(
        marker and marker.get("active") and marker.get("mode") == "container"
    )

    raw_results: Dict[str, Tuple[str, str]] = {}

    # 1. docker
    rc_dock, _, err_dock = _run_cmd([docker, "ps", "-q"], timeout=15)
    docker_ok = rc_dock == 0
    raw_results["docker"] = ("ok", "ok") if docker_ok else ("fail", f"rc={rc_dock} {err_dock}".strip())

    # 2-4b. containers
    for cname, key in (
        ("kuebiko", "container_app"),
        ("readonly", "container_readonly"),
        ("postgres", "container_postgres"),
        ("backup", "container_backup"),
        ("tunnel", "container_tunnel"),
        ("claude-bridge", "container_claude_bridge"),
    ):
        if not docker_ok:
            raw_results[key] = ("unknown", "docker_down")
        else:
            rc_c, out_c, err_c = _run_cmd(
                [docker, "inspect", "-f", "{{.State.Running}}", cname], timeout=10
            )
            if rc_c == 0 and out_c == "true":
                raw_results[key] = ("ok", "running")
            else:
                raw_results[key] = ("fail", f"running={out_c or 'false'} rc={rc_c} {err_c}".strip())

    app_running = raw_results["container_app"][0] == "ok"

    # 5. app_http
    if not docker_ok or not app_running:
        raw_results["app_http"] = ("unknown", "container_app_down")
    else:
        code, _, err_h = _http_get_json(f"{app_base}/api/health", timeout=10)
        if code == 200:
            raw_results["app_http"] = ("ok", "200")
        else:
            raw_results["app_http"] = ("fail", f"http={code} {err_h}".strip())

    app_http_ok = raw_results["app_http"][0] == "ok"
    hs_data: Optional[Dict[str, Any]] = None
    if app_http_ok:
        hs_code, hs_json, _ = _http_get_json(f"{app_base}/api/v1/health-status", timeout=30)
        if hs_code == 200 and isinstance(hs_json, dict):
            hs_data = hs_json

    # 5b. webhooks
    if not app_http_ok or hs_data is None or "webhooks_missing" not in hs_data:
        raw_results["webhooks"] = ("unknown", "health_status_no_webhooks_field")
    else:
        missing = hs_data.get("webhooks_missing")
        if isinstance(missing, list) and len(missing) > 0:
            channels = ",".join(str(x) for x in missing)
            raw_results["webhooks"] = ("fail", f"missing_channels={channels}")
        else:
            raw_results["webhooks"] = ("ok", "all_configured")

    # 6. collect_age
    if not docker_ok or not app_running:
        raw_results["collect_age"] = ("unknown", "container_app_down")
    elif not app_http_ok:
        raw_results["collect_age"] = ("unknown", "app_http_down")
    else:
        age_min: Optional[int] = None
        if hs_data and isinstance(hs_data.get("collection"), dict):
            val = hs_data["collection"].get("age_minutes")
            if isinstance(val, (int, float)):
                age_min = int(val)
        if age_min is None:
            jc, jjson, _ = _http_get_json(f"{app_base}/api/v1/jobs", timeout=15)
            if jc == 200 and isinstance(jjson, dict):
                jobs_list = jjson.get("jobs") or []
                for j in jobs_list:
                    if isinstance(j, dict) and j.get("id") == "hourly-collect":
                        lr = j.get("last_run") or {}
                        if lr.get("status") == "succeeded" and lr.get("ran_at"):
                            ts_e = _parse_iso_epoch(str(lr["ran_at"]))
                            if ts_e is not None:
                                age_min = max(0, (now - ts_e) // 60)
                        elif lr.get("status") == "succeeded" and lr.get("last_run_at"):
                            ts_e = _parse_iso_epoch(str(lr["last_run_at"]))
                            if ts_e is not None:
                                age_min = max(0, (now - ts_e) // 60)
                        break
        if age_min is None:
            raw_results["collect_age"] = ("unknown", "no_collection_age")
        elif age_min > COLLECT_AGE_LIMIT_MINUTES:
            raw_results["collect_age"] = (
                "fail",
                f"age={age_min}m (>{COLLECT_AGE_LIMIT_MINUTES}m)",
            )
        else:
            raw_results["collect_age"] = ("ok", f"age={age_min}m")

    # 7. ollama
    oc, _, oerr = _http_get_json(f"{ollama_base}/api/tags", timeout=10)
    raw_results["ollama"] = ("ok", "200") if oc == 200 else ("fail", f"http={oc} {oerr}".strip())

    # 8. ollama_settings
    exp_ctx_raw = env_map.get("OLLAMA_CONTEXT_LENGTH_EXPECTED", "").strip()
    exp_ctx: Optional[int] = int(exp_ctx_raw) if exp_ctx_raw.isdigit() else None
    olog = ollama_log_path or (Path.home() / ".ollama" / "logs" / "server.log")
    os_status, os_detail = parse_ollama_server_config(olog, expected_ctx=exp_ctx)
    if os_status == "unknown" and os_detail == "server_config_not_found":
        prev_os = prev_checks.get("ollama_settings")
        if prev_os and prev_os.get("status") in ("ok", "warn"):
            os_status = str(prev_os["status"])
            os_detail = str(prev_os.get("detail", ""))
    raw_results["ollama_settings"] = (os_status, os_detail)

    # 9-13. disk, backup, offsite, deploy_stamp, checkout
    raw_results["disk"] = _check_disk(repo)
    raw_results["backup"] = _check_backup(repo, now)
    raw_results["offsite"] = _check_offsite(repo, now, env_map)
    raw_results["deploy_stamp"] = _check_deploy_stamp(repo, now)
    raw_results["checkout"] = _check_checkout(repo)

    # Update streaks and collect notifications
    new_checks: Dict[str, Dict[str, Any]] = {}
    notice_lines: List[str] = []
    pending_notified_true: List[str] = []

    for name, threshold, notifies in CHECK_SPEC:
        status, detail = raw_results[name]
        if marker_unreadable and name == "container_app":
            detail = f"{detail}; marker_unreadable" if detail else "marker_unreadable"
        prev = prev_checks.get(name) or {}
        prev_status = str(prev.get("status", "ok"))
        prev_streak = int(prev.get("streak", 0))
        prev_since = int(prev.get("since_epoch", now))
        prev_notified = bool(prev.get("notified", False))

        if status == "unknown":
            entry = {
                "status": "unknown",
                "streak": prev_streak,
                "since_epoch": prev_since,
                "notified": prev_notified,
                "detail": detail,
            }
            new_checks[name] = entry
            continue

        if status == prev_status:
            streak = prev_streak + 1 if status in ("fail", "warn") else 0
            since_epoch = prev_since if status in ("fail", "warn") else now
        else:
            streak = 1 if status in ("fail", "warn") else 0
            since_epoch = now

        notified = prev_notified
        suppressed = container_marker_active and name in _CONTAINER_SUPPRESSED_BY_MARKER

        if status == "ok":
            if prev_notified:
                down_min = max(0, (now - prev_since) // 60)
                notice_lines.append(f"kuebiko ホスト監視: {name} 復旧 ({down_min} 分)")
                notified = False
        elif status == "fail" and notifies and not suppressed:
            if streak >= threshold and not notified:
                down_min = max(0, (now - since_epoch) // 60)
                extra = f" [{detail}]" if name == "webhooks" and detail else ""
                notice_lines.append(f"kuebiko ホスト監視: {name} fail ({down_min} 分){extra}")
                pending_notified_true.append(name)

        new_checks[name] = {
            "status": status,
            "streak": streak,
            "since_epoch": since_epoch,
            "notified": notified,
            "detail": detail,
        }

    # Auto-start kuebiko / readonly (never postgres)
    autostart = dict(prev_state.get("autostart") or {"window_start_epoch": now, "count": 0})
    if now - int(autostart.get("window_start_epoch", 0)) > 3600:
        autostart = {"window_start_epoch": now, "count": 0}

    if not dry_run and enabled_flag.exists() and not container_marker_active and docker_ok:
        for check_key, cname in (("container_app", "kuebiko"), ("container_readonly", "readonly")):
            ck = new_checks[check_key]
            if (
                ck["status"] == "fail"
                and int(ck["streak"]) >= AUTOSTART_STREAK
                and int(autostart["count"]) < AUTOSTART_MAX_PER_HOUR
            ):
                rc_s, _, err_s = _run_cmd([docker, "start", cname], timeout=30)
                autostart["count"] = int(autostart["count"]) + 1
                res_label = "ok" if rc_s == 0 else f"failed({err_s or rc_s})"
                down_min = max(0, (now - int(ck["since_epoch"])) // 60)
                notice_lines.append(
                    f"kuebiko ホスト監視: {cname} 自動起動 {res_label} ({down_min} 分)"
                )

    # Marker cleanup
    if not dry_run and marker is not None and not marker.get("active"):
        eff_until = int(marker["effective_until_epoch"])
        if marker.get("mode") == "jobs" and now > eff_until + 120 and app_http_ok:
            prod_pause = repo / "scripts" / "prod_pause.sh"
            if prod_pause.is_file():
                _run_cmd(["/bin/bash", str(prod_pause), "--restore", "--force"], timeout=60)
        elif marker.get("mode") == "container":
            try:
                marker_path.unlink()
            except OSError:
                pass

    # Ollama auto-restart (HO-04): streak >= 3 and < 2 restarts per hour
    ollama_restart = dict(
        prev_state.get("ollama_restart") or {"window_start_epoch": now, "count": 0}
    )
    if now - int(ollama_restart.get("window_start_epoch", 0)) > 3600:
        ollama_restart = {"window_start_epoch": now, "count": 0}

    if (
        not dry_run
        and new_checks["ollama"]["status"] == "fail"
        and int(new_checks["ollama"]["streak"]) >= OLLAMA_RESTART_STREAK
        and int(ollama_restart["count"]) < OLLAMA_RESTART_MAX_PER_HOUR
    ):
        rc_o, err_o = restart_ollama()
        ollama_restart["count"] = int(ollama_restart["count"]) + 1
        res_o = "ok" if rc_o == 0 else f"failed({err_o or rc_o})"
        down_min = max(0, (now - int(new_checks["ollama"]["since_epoch"])) // 60)
        notice_lines.append(f"kuebiko ホスト監視: Ollama 再起動 {res_o} ({down_min} 分)")

    # External dead-man ping (HO-04): only when app_http and collect_age are both ok
    last_ping_epoch = int(prev_state.get("last_ping_epoch", 0))
    if (
        not dry_run
        and health_ping_url
        and new_checks["app_http"]["status"] == "ok"
        and new_checks["collect_age"]["status"] == "ok"
        and (now - last_ping_epoch) >= HEALTH_PING_INTERVAL_SECONDS
    ):
        ok_ping, _ = pinger(health_ping_url)
        if ok_ping:
            last_ping_epoch = now

    # Daily host log trim (HO-13, preserves inode)
    last_log_trim_epoch = int(prev_state.get("last_log_trim_epoch", 0))
    if not dry_run and (now - last_log_trim_epoch) >= LOG_TRIM_INTERVAL_SECONDS:
        trim_host_logs()
        last_log_trim_epoch = now

    # Deliver coalesced Discord notification
    if notice_lines and not dry_run:
        if not webhook_url:
            for k in pending_notified_true:
                d = new_checks[k]["detail"]
                new_checks[k]["detail"] = f"{d}; webhook_missing" if d else "webhook_missing"
        else:
            ok_send, _ = sender(webhook_url, "\n".join(notice_lines))
            if ok_send:
                for k in pending_notified_true:
                    new_checks[k]["notified"] = True

    state: Dict[str, Any] = {
        "version": 1,
        "checked_at_epoch": now,
        "checks": new_checks,
        "autostart": autostart,
        "ollama_restart": ollama_restart,
        "last_ping_epoch": last_ping_epoch,
        "last_log_trim_epoch": last_log_trim_epoch,
    }

    if not dry_run:
        _save_state_atomic(checks_path, state)
    return state


def main(argv: Optional[List[str]] = None) -> int:
    os.environ["TZ"] = "Asia/Tokyo"
    if hasattr(time, "tzset"):
        time.tzset()

    parser = argparse.ArgumentParser(description="Kuebiko host-side operational checks (M4)")
    parser.add_argument("--repo", required=True, help="Path to kuebiko repository")
    parser.add_argument("--env-file", default=None, help="Path to .env file")
    parser.add_argument("--dry-run", action="store_true", help="Print JSON only, no side effects")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    if not repo.is_dir():
        print(f"repo not found: {repo}", file=sys.stderr)
        return 2
    env_file = Path(args.env_file).resolve() if args.env_file else (repo / ".env")

    if not args.dry_run and seconds_since_wake() < WAKE_GRACE_SECONDS:
        return 0

    lock_dir = repo / "data" / "host_watchdog"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / "checks.lock"
    lock_fh = lock_path.open("w", encoding="utf-8")
    try:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 3
        state = run_checks(repo, env_file, dry_run=args.dry_run)
        if args.dry_run:
            print(json.dumps(state, ensure_ascii=False, indent=2))
        return 0
    finally:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        lock_fh.close()


if __name__ == "__main__":
    sys.exit(main())
