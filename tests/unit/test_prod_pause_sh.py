"""Tests for scripts/prod_pause.sh (M4 / HO-03)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "prod_pause.sh"


class _FakeJobsAPI:
    def __init__(self) -> None:
        self.jobs: dict[str, dict[str, Any]] = {
            "hourly-collect": {
                "id": "hourly-collect",
                "enabled": True,
                "kind": "chain",
                "chain_id": None,
                "protection": "critical",
                "next_run_at": None,
                "running_since": None,
                "last_run": {"status": "succeeded"},
            },
            "job-recovery-watchdog": {
                "id": "job-recovery-watchdog",
                "enabled": True,
                "kind": "bespoke",
                "chain_id": None,
                "protection": "critical",
                "next_run_at": None,
                "running_since": None,
                "last_run": {"status": "succeeded"},
            },
        }
        self.toggles: list[tuple[str, bool]] = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def address_string(self) -> str:
                return "127.0.0.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                _ = fmt, args

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/api/v1/jobs":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps({"jobs": list(parent.jobs.values())}).encode("utf-8")
                    )
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self) -> None:  # noqa: N802
                n = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                if self.path == "/api/v1/jobs/batch-toggle":
                    for jid, en in (body.get("jobs") or {}).items():
                        enabled = bool(en)
                        parent.jobs[jid]["enabled"] = enabled
                        parent.toggles.append((jid, enabled))
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"ok": True}).encode("utf-8"))
                    return
                parts = self.path.strip("/").split("/")
                # api/v1/jobs/<id>/toggle
                jid = parts[3]
                enabled = bool(body.get("enabled"))
                parent.jobs[jid]["enabled"] = enabled
                parent.toggles.append((jid, enabled))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": True}).encode("utf-8"))

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _base_env(tmp_path: Path, api_url: str, **extra: str) -> dict[str, str]:
    repo = tmp_path / "repo"
    (repo / "data").mkdir(parents=True, exist_ok=True)
    real_root = Path(__file__).resolve().parents[2]
    for sub in (
        "scripts/lib/deploy_lock.sh",
        "scripts/gpu_window/pause_jobs.py",
        "scripts/gpu_window/gpu_window_common.py",
    ):
        dst = repo / sub
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            dst.symlink_to(real_root / sub)
    return {
        **os.environ,
        "KUEBIKO_REPO": str(repo),
        "KUEBIKO_API_URL": api_url,
        "KUEBIKO_MARKER_PATH": str(repo / "data" / "maintenance_pause.json"),
        "KUEBIKO_PYTHON_BIN": sys.executable,
        **extra,
    }


def test_restores_when_command_fails(tmp_path: Path) -> None:
    api = _FakeJobsAPI()
    try:
        env = _base_env(tmp_path, api.url, PROD_PAUSE_TIMER_SECONDS="60")
        res = subprocess.run(
            ["/bin/bash", str(SCRIPT), "--max-minutes", "10", "--", "sh", "-c", "exit 7"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 7
        assert all(j["enabled"] for j in api.jobs.values())
        assert not (tmp_path / "repo" / "data" / "maintenance_pause.json").exists()
    finally:
        api.close()


def test_timer_restores_after_parent_killed(tmp_path: Path) -> None:
    api = _FakeJobsAPI()
    try:
        ready_file = tmp_path / "cmd_started"
        env = _base_env(tmp_path, api.url, PROD_PAUSE_TIMER_SECONDS="2")
        proc = subprocess.Popen(
            [
                "/bin/bash",
                str(SCRIPT),
                "--max-minutes",
                "10",
                "--",
                "sh",
                "-c",
                f"touch '{ready_file}' && sleep 30",
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        # Wait until stop, lock release, and detached timer launch have all completed
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not ready_file.exists():
            time.sleep(0.05)
        assert ready_file.exists()
        assert not api.jobs["hourly-collect"]["enabled"]

        # SIGKILL parent prod_pause.sh so its trap cannot run
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)

        # Detached timer must restore jobs within a few seconds
        deadline2 = time.monotonic() + 10.0
        while time.monotonic() < deadline2 and not all(j["enabled"] for j in api.jobs.values()):
            time.sleep(0.1)
        assert all(j["enabled"] for j in api.jobs.values())
    finally:
        api.close()


def test_time_limit_returns_124_and_restores(tmp_path: Path) -> None:
    api = _FakeJobsAPI()
    try:
        env = _base_env(
            tmp_path,
            api.url,
            PROD_PAUSE_TIMER_SECONDS="60",
            PROD_PAUSE_LIMIT_SECONDS="2",
        )
        res = subprocess.run(
            ["/bin/bash", str(SCRIPT), "--max-minutes", "10", "--", "sleep", "30"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 124
        assert all(j["enabled"] for j in api.jobs.values())
    finally:
        api.close()
