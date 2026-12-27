"""Tests for scripts/deploy_app.sh (M4 / HO-14 / HO-15 / HO-02)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "deploy_app.sh"


def _write_exe(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _init_main_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "t@e"], cwd=repo, check=True, capture_output=True
    )
    (repo / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (repo / ".env").write_text(
        "DISCORD_WEBHOOK_OPS=https://discord.example/fake-ops-token\n", encoding="utf-8"
    )
    subprocess.run(["git", "add", "docker-compose.yml"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


class _FakeApp:
    def __init__(self, *, jobs: list[dict[str, Any]] | None = None) -> None:
        self.jobs = jobs or []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def address_string(self) -> str:
                return "127.0.0.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                _ = fmt, args

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/api/health":
                    body: Any = {"ok": True}
                elif self.path == "/api/v1/health-status":
                    body = {"checks": [{"name": "db", "status": "ok"}]}
                elif self.path == "/api/v1/public/news":
                    body = {"items": []}
                elif self.path == "/api/v1/jobs":
                    body = {"jobs": parent.jobs, "scheduler_available": True}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode("utf-8"))

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _make_fake_docker(
    bin_dir: Path,
    *,
    long_tx_row: str = "",
    pre_tags: list[tuple[str, str]] | None = None,
    call_log: Path | None = None,
) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    dock = bin_dir / "docker"
    log_line = f'echo "$@" >> "{call_log}"' if call_log else ":"
    tags_out = "\\n".join(f"{ts}\\t{tag}" for ts, tag in (pre_tags or []))
    _write_exe(
        dock,
        f"""
{log_line}
case "$1" in
  info) exit 0 ;;
  exec)
    printf 'SET\\n{long_tx_row}\\n'
    exit 0
    ;;
  compose)
    shift
    while [ $# -gt 0 ]; do
      case "$1" in
        -f) shift; shift ;;
        logs) echo "fake container log line"; exit 0 ;;
        up) exit 0 ;;
        *) shift ;;
      esac
    done
    exit 0
    ;;
  image)
    exit 0
    ;;
  images)
    printf '{tags_out}\\n'
    exit 0
    ;;
  tag)
    exit 0
    ;;
  inspect)
    echo "healthy"
    exit 0
    ;;
esac
exit 0
""",
    )
    return dock


def _run_deploy(
    repo: Path, dock: Path, app_url: str, *args: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "KUEBIKO_REPO": str(repo),
        "KUEBIKO_DOCKER_BIN": str(dock),
        "KUEBIKO_PYTHON_BIN": sys.executable,
        "KUEBIKO_APP_URL": app_url,
        "KUEBIKO_READONLY_URL": app_url,
        "DEPLOY_NOW_MINUTE": "20",
        "DEPLOY_SKIP_UV_CHECKS": "1",
        **(extra_env or {}),
    }
    return subprocess.run(
        ["/bin/bash", str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_refuses_outside_minute_window(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_main_repo(repo)
    dock = _make_fake_docker(tmp_path / "bin")
    app = _FakeApp()
    try:
        res = _run_deploy(repo, dock, app.url, "--check", extra_env={"DEPLOY_NOW_MINUTE": "05"})
        assert res.returncode == 3
    finally:
        app.close()


def test_refuses_long_transaction(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_main_repo(repo)
    dock = _make_fake_docker(tmp_path / "bin", long_tx_row="42|pg_dump|active|00:02:10")
    app = _FakeApp()
    try:
        res = _run_deploy(repo, dock, app.url, "--check")
        assert res.returncode == 5
    finally:
        app.close()


def test_refuses_running_job(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_main_repo(repo)
    dock = _make_fake_docker(tmp_path / "bin")
    app = _FakeApp(jobs=[{"id": "hourly-collect", "running_since": "2026-12-27T12:00:00Z"}])
    try:
        res = _run_deploy(repo, dock, app.url, "--check")
        assert res.returncode == 4
    finally:
        app.close()


def test_retention_keeps_ten_pre_tags(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_main_repo(repo)
    call_log = tmp_path / "docker.log"
    pre_tags = [
        (f"2026-12-{10 + i:02d} 12:00:00 +0900", f"kuebiko:pre-202612{10 + i:02d}-1200-abc{i:02d}")
        for i in range(13)
    ] + [("2026-12-01 00:00:00 +0900", "kuebiko:latest")]
    dock = _make_fake_docker(tmp_path / "bin", pre_tags=pre_tags, call_log=call_log)
    app = _FakeApp()
    try:
        res = _run_deploy(repo, dock, app.url)
        assert res.returncode == 0, res.stderr
        calls = call_log.read_text(encoding="utf-8").splitlines()
        removed = [c for c in calls if c.startswith("image rm ")]
        # 13 pre-* tags -> oldest 3 removed, newest 10 kept, latest NEVER removed
        assert len(removed) == 3
        assert all("kuebiko:pre-" in r for r in removed)
        assert not any("kuebiko:latest" in r for r in removed)
    finally:
        app.close()


def test_captures_logs_before_up(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_main_repo(repo)
    call_log = tmp_path / "docker.log"
    dock = _make_fake_docker(tmp_path / "bin", call_log=call_log)
    app = _FakeApp()
    try:
        res = _run_deploy(repo, dock, app.url)
        assert res.returncode == 0, res.stderr
        calls = call_log.read_text(encoding="utf-8").splitlines()
        logs_idx = next(i for i, c in enumerate(calls) if " logs --no-color " in c)
        up_idx = next(i for i, c in enumerate(calls) if " up -d --build kuebiko readonly" in c)
        assert logs_idx < up_idx
        gz_files = list((repo / "data" / "logs" / "deploy").glob("*.log.gz"))
        assert len(gz_files) == 1
        assert (repo / "data" / "deploy_app_last.json").is_file()
    finally:
        app.close()


def test_refuses_missing_webhook_key_in_dotenv(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_main_repo(repo)
    (repo / ".env").write_text("OTHER_SECRET=do-not-print-me\n", encoding="utf-8")
    dock = _make_fake_docker(tmp_path / "bin")
    app = _FakeApp()
    try:
        res = _run_deploy(repo, dock, app.url, "--check")
        assert res.returncode == 2
        combined = res.stdout + res.stderr
        assert "DISCORD_WEBHOOK_" in combined
        assert "do-not-print-me" not in combined
    finally:
        app.close()


def test_refuses_deploy_from_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_main_repo(repo)
    wt = tmp_path / "wt"
    subprocess.run(
        ["git", "worktree", "add", "-b", "wt-branch", str(wt)],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    (wt / ".env").write_text("DISCORD_WEBHOOK_OPS=https://discord.example/x\n", encoding="utf-8")
    dock = _make_fake_docker(tmp_path / "bin")
    app = _FakeApp()
    try:
        res = _run_deploy(wt, dock, app.url, "--check", "--allow-dirty")
        assert res.returncode == 10
        assert "worktree" in (res.stdout + res.stderr)
    finally:
        app.close()
