"""Tests for scripts/host_checks.py (M4 / HO-02 / HO-03 / HO-04 / HO-13)."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(_SCRIPTS))
import host_checks as hc  # noqa: E402


def _write_exe(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _init_git_repo(repo: Path, branch: str = "main") -> None:
    subprocess.run(["git", "init", "-b", branch], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "t@e"], cwd=repo, check=True, capture_output=True
    )
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def _make_fake_docker(
    bin_dir: Path,
    *,
    docker_ok: bool = True,
    running: dict[str, bool] | None = None,
    start_log: Path | None = None,
) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    run_map = running or {"kuebiko": True, "readonly": True, "postgres": True}
    cases = "\n".join(
        f'  {k}) echo "{"true" if v else "false"}"; exit 0 ;;' for k, v in run_map.items()
    )
    log_stmt = f'echo "$2" >> "{start_log}"' if start_log else ":"
    dock = bin_dir / "docker"
    _write_exe(
        dock,
        f"""
case "$1" in
  ps) exit {0 if docker_ok else 1} ;;
  inspect)
    case "$4" in
{cases}
      *) echo "false"; exit 1 ;;
    esac
    ;;
  start)
    {log_stmt}
    exit 0
    ;;
esac
exit 0
""",
    )
    return dock


class _MockServer:
    def __init__(self, routes: dict[str, tuple[int, Any]]) -> None:
        self.routes = routes
        self.hits: list[str] = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parent.hits.append(self.path)
                code, body = parent.routes.get(self.path, (404, {}))
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode("utf-8"))

            def address_string(self) -> str:
                return "127.0.0.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                _ = fmt, args

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _seed_healthy_repo(tmp_path: Path, now: int) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    (repo / "data" / "backups").mkdir(parents=True)
    (repo / "data" / "host_watchdog").mkdir(parents=True)
    _init_git_repo(repo)
    dump = repo / "data" / "backups" / "kuebiko_20261227_180000.dump"
    dump.write_bytes(b"ok")
    os.utime(dump, (now - 3600, now - 3600))
    (repo / "data" / "backups" / "last_ok.json").write_text(
        json.dumps({"ts_epoch": now - 3600, "file": dump.name}), encoding="utf-8"
    )
    (repo / "data" / "offsite_backup_ok.json").write_text(
        json.dumps({"ts_epoch": now - 3600}), encoding="utf-8"
    )
    env_file = repo / ".env"
    env_file.write_text(
        "DISCORD_WEBHOOK_OPS=https://discord.example/secret-token-xyz\n", encoding="utf-8"
    )
    return repo, env_file


def _make_recorder(sent: list[str]) -> Any:
    def _send(_url: str, msg: str) -> tuple[bool, str]:
        sent.append(msg)
        return True, "ok"

    return _send


def test_notifies_once_per_streak_and_on_recovery(tmp_path: Path) -> None:
    now = 1_800_000_000
    repo, env_file = _seed_healthy_repo(tmp_path, now)
    dock_down = _make_fake_docker(
        tmp_path / "bin_down", running={"kuebiko": False, "readonly": True, "postgres": True}
    )
    dock_up = _make_fake_docker(
        tmp_path / "bin_up", running={"kuebiko": True, "readonly": True, "postgres": True}
    )
    srv = _MockServer(
        {
            "/api/health": (200, {"ok": True}),
            "/api/v1/health-status": (
                200,
                {"webhooks_missing": [], "collection": {"age_minutes": 10}},
            ),
            "/api/tags": (200, {"models": []}),
        }
    )
    sent: list[str] = []
    try:
        for i in range(4):
            hc.run_checks(
                repo,
                env_file,
                now_epoch=now + i * 300,
                docker_bin=str(dock_down),
                app_url=srv.url,
                ollama_url=srv.url,
                ollama_log_path=tmp_path / "no.log",
                send_webhook_fn=_make_recorder(sent),
            )
        # Threshold is 3 -> must notify exactly once on 3rd failure, not on 4th
        assert len(sent) == 1
        assert "container_app" in sent[0]

        # Recovery -> sends exactly 1 recovery message
        hc.run_checks(
            repo,
            env_file,
            now_epoch=now + 5 * 300,
            docker_bin=str(dock_up),
            app_url=srv.url,
            ollama_url=srv.url,
            ollama_log_path=tmp_path / "no.log",
            send_webhook_fn=_make_recorder(sent),
        )
        assert len(sent) == 2
        assert "復旧" in sent[1]
    finally:
        srv.close()


def test_stopped_app_is_started_after_six_failures(tmp_path: Path) -> None:
    now = 1_800_000_000
    repo, env_file = _seed_healthy_repo(tmp_path, now)
    (repo / "data" / "host_watchdog" / ".orbstack_watchdog_enabled").write_text(
        "1", encoding="utf-8"
    )
    start_log = tmp_path / "started.log"
    dock = _make_fake_docker(
        tmp_path / "bin",
        running={"kuebiko": False, "readonly": True, "postgres": False},
        start_log=start_log,
    )
    srv = _MockServer({"/api/tags": (200, {"models": []})})
    try:
        for i in range(5):
            hc.run_checks(
                repo,
                env_file,
                now_epoch=now + i * 300,
                docker_bin=str(dock),
                app_url=srv.url,
                ollama_url=srv.url,
                ollama_log_path=tmp_path / "no.log",
                send_webhook_fn=lambda _u, _m: (True, "ok"),
            )
        assert not start_log.exists()

        # 6th failure -> auto-starts kuebiko, NEVER postgres
        hc.run_checks(
            repo,
            env_file,
            now_epoch=now + 5 * 300,
            docker_bin=str(dock),
            app_url=srv.url,
            ollama_url=srv.url,
            ollama_log_path=tmp_path / "no.log",
            send_webhook_fn=lambda _u, _m: (True, "ok"),
        )
        started = start_log.read_text(encoding="utf-8").splitlines()
        assert started == ["kuebiko"]
    finally:
        srv.close()


def test_container_marker_suppresses_start_and_notice(tmp_path: Path) -> None:
    now = 1_800_000_000
    repo, env_file = _seed_healthy_repo(tmp_path, now)
    (repo / "data" / "host_watchdog" / ".orbstack_watchdog_enabled").write_text(
        "1", encoding="utf-8"
    )
    (repo / "data" / "maintenance_pause.json").write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "container",
                "since_epoch": now - 60,
                "until_epoch": now + 3600,
                "reason": "deploy",
                "token": "t1",
                "stopped_jobs": [],
            }
        ),
        encoding="utf-8",
    )
    start_log = tmp_path / "started.log"
    dock = _make_fake_docker(
        tmp_path / "bin",
        running={"kuebiko": False, "readonly": True, "postgres": True},
        start_log=start_log,
    )
    srv = _MockServer({"/api/tags": (200, {"models": []})})
    sent: list[str] = []
    try:
        for i in range(6):
            hc.run_checks(
                repo,
                env_file,
                now_epoch=now + i * 300,
                docker_bin=str(dock),
                app_url=srv.url,
                ollama_url=srv.url,
                ollama_log_path=tmp_path / "no.log",
                send_webhook_fn=_make_recorder(sent),
            )
        assert not start_log.exists()
        assert sent == []
    finally:
        srv.close()


def test_jobs_marker_does_not_suppress_start(tmp_path: Path) -> None:
    now = 1_800_000_000
    repo, env_file = _seed_healthy_repo(tmp_path, now)
    (repo / "data" / "host_watchdog" / ".orbstack_watchdog_enabled").write_text(
        "1", encoding="utf-8"
    )
    (repo / "data" / "maintenance_pause.json").write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": now - 60,
                "until_epoch": now + 3600,
                "reason": "eval",
                "token": "t1",
                "stopped_jobs": ["hourly-collect"],
            }
        ),
        encoding="utf-8",
    )
    start_log = tmp_path / "started.log"
    dock = _make_fake_docker(
        tmp_path / "bin",
        running={"kuebiko": False, "readonly": True, "postgres": True},
        start_log=start_log,
    )
    srv = _MockServer({"/api/tags": (200, {"models": []})})
    try:
        for i in range(6):
            hc.run_checks(
                repo,
                env_file,
                now_epoch=now + i * 300,
                docker_bin=str(dock),
                app_url=srv.url,
                ollama_url=srv.url,
                ollama_log_path=tmp_path / "no.log",
                send_webhook_fn=lambda _u, _m: (True, "ok"),
            )
        assert start_log.read_text(encoding="utf-8").splitlines() == ["kuebiko"]
    finally:
        srv.close()


def test_expired_jobs_marker_triggers_restore(tmp_path: Path) -> None:
    now = 1_800_000_000
    repo, env_file = _seed_healthy_repo(tmp_path, now)
    (repo / "data" / "maintenance_pause.json").write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": now - 1000,
                "until_epoch": now - 200,  # expired > 120s ago
                "reason": "eval",
                "token": "t1",
                "stopped_jobs": ["hourly-collect"],
            }
        ),
        encoding="utf-8",
    )
    restore_log = tmp_path / "restore.log"
    (repo / "scripts").mkdir(parents=True)
    _write_exe(repo / "scripts" / "prod_pause.sh", f'echo "$@" > "{restore_log}"\n')

    dock = _make_fake_docker(tmp_path / "bin")
    srv = _MockServer(
        {
            "/api/health": (200, {"ok": True}),
            "/api/v1/health-status": (
                200,
                {"webhooks_missing": [], "collection": {"age_minutes": 10}},
            ),
            "/api/tags": (200, {"models": []}),
        }
    )
    try:
        hc.run_checks(
            repo,
            env_file,
            now_epoch=now,
            docker_bin=str(dock),
            app_url=srv.url,
            ollama_url=srv.url,
            ollama_log_path=tmp_path / "no.log",
            send_webhook_fn=lambda _u, _m: (True, "ok"),
        )
        assert restore_log.read_text(encoding="utf-8").strip() == "--restore --force"
    finally:
        srv.close()


def test_docker_down_marks_container_checks_unknown(tmp_path: Path) -> None:
    now = 1_800_000_000
    repo, env_file = _seed_healthy_repo(tmp_path, now)
    dock = _make_fake_docker(tmp_path / "bin", docker_ok=False)
    srv = _MockServer({"/api/tags": (200, {"models": []})})
    try:
        state = hc.run_checks(
            repo,
            env_file,
            now_epoch=now,
            docker_bin=str(dock),
            app_url=srv.url,
            ollama_url=srv.url,
            ollama_log_path=tmp_path / "no.log",
            send_webhook_fn=lambda _u, _m: (True, "ok"),
        )
        checks = state["checks"]
        assert checks["docker"]["status"] == "fail"
        for k in (
            "container_app",
            "container_readonly",
            "container_postgres",
            "app_http",
            "collect_age",
        ):
            assert checks[k]["status"] == "unknown"
    finally:
        srv.close()


def test_disk_and_backup_thresholds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1_800_000_000
    repo, env_file = _seed_healthy_repo(tmp_path, now)
    # 70 GB free -> fail
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _p: shutil._ntuple_diskusage(1000 * 1024**3, 930 * 1024**3, 70 * 1024**3),
    )
    assert hc._check_disk(repo)[0] == "fail"
    # 120 GB free -> warn
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _p: shutil._ntuple_diskusage(1000 * 1024**3, 880 * 1024**3, 120 * 1024**3),
    )
    assert hc._check_disk(repo)[0] == "warn"
    # Backup 40h old -> warn; 60h old -> fail
    dump = next((repo / "data" / "backups").glob("kuebiko_*.dump"))
    os.utime(dump, (now - 40 * 3600, now - 40 * 3600))
    assert hc._check_backup(repo, now)[0] == "warn"
    os.utime(dump, (now - 60 * 3600, now - 60 * 3600))
    assert hc._check_backup(repo, now)[0] == "fail"


def test_webhook_url_never_written_to_state_or_log(tmp_path: Path) -> None:
    now = 1_800_000_000
    repo, env_file = _seed_healthy_repo(tmp_path, now)
    dock = _make_fake_docker(
        tmp_path / "bin", running={"kuebiko": False, "readonly": True, "postgres": True}
    )
    srv = _MockServer({"/api/tags": (200, {"models": []})})
    try:
        for i in range(3):
            hc.run_checks(
                repo,
                env_file,
                now_epoch=now + i * 300,
                docker_bin=str(dock),
                app_url=srv.url,
                ollama_url=srv.url,
                ollama_log_path=tmp_path / "no.log",
                send_webhook_fn=lambda _u, _m: (False, "URLError"),
            )
        state_text = (repo / "data" / "host_watchdog" / "checks.json").read_text(encoding="utf-8")
        assert "secret-token-xyz" not in state_text
        assert "discord.example" not in state_text
    finally:
        srv.close()


def test_checkout_drift_warns_off_main(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_git_repo(repo, branch="feature/test")
    st, detail = hc._check_checkout(repo)
    assert st == "warn"
    assert "feature/test" in detail


def test_ollama_settings_parsed_from_server_config(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    log.write_text(
        'time=2026-12-27 level=INFO msg="server config" '
        'env="map[OLLAMA_CONTEXT_LENGTH:65536 OLLAMA_NUM_PARALLEL:1]"\n',
        encoding="utf-8",
    )
    assert hc.parse_ollama_server_config(log, expected_ctx=65536)[0] == "ok"
    assert hc.parse_ollama_server_config(log, expected_ctx=32768)[0] == "warn"
    log.write_text(
        'time=2026-12-27 level=INFO msg="server config" env="map[OLLAMA_NUM_PARALLEL:0]"\n',
        encoding="utf-8",
    )
    assert hc.parse_ollama_server_config(log)[0] == "warn"


def test_ping_only_when_app_and_collect_ok(tmp_path: Path) -> None:
    now = 1_800_000_000
    repo, env_file = _seed_healthy_repo(tmp_path, now)
    env_file.write_text(
        env_file.read_text(encoding="utf-8") + "HEALTH_PING_URL=https://hc-ping.example/abc123\n",
        encoding="utf-8",
    )
    dock = _make_fake_docker(tmp_path / "bin")
    pings: list[str] = []

    def _ping(url: str) -> tuple[bool, str]:
        pings.append(url)
        return True, "http_200"

    # Case 1: collect_age stale (>240m) -> must NOT ping
    srv_stale = _MockServer(
        {
            "/api/health": (200, {"ok": True}),
            "/api/v1/health-status": (
                200,
                {"webhooks_missing": [], "collection": {"age_minutes": 300}},
            ),
            "/api/tags": (200, {"models": []}),
        }
    )
    try:
        hc.run_checks(
            repo,
            env_file,
            now_epoch=now,
            docker_bin=str(dock),
            app_url=srv_stale.url,
            ollama_url=srv_stale.url,
            ollama_log_path=tmp_path / "no.log",
            send_webhook_fn=lambda _u, _m: (True, "ok"),
            ping_fn=_ping,
        )
        assert pings == []
    finally:
        srv_stale.close()

    # Case 2: app_http + collect_age both ok -> pings once, throttled 55m, pings again after 56m
    srv_ok = _MockServer(
        {
            "/api/health": (200, {"ok": True}),
            "/api/v1/health-status": (
                200,
                {"webhooks_missing": [], "collection": {"age_minutes": 15}},
            ),
            "/api/tags": (200, {"models": []}),
        }
    )
    try:
        hc.run_checks(
            repo,
            env_file,
            now_epoch=now + 60,
            docker_bin=str(dock),
            app_url=srv_ok.url,
            ollama_url=srv_ok.url,
            ollama_log_path=tmp_path / "no.log",
            send_webhook_fn=lambda _u, _m: (True, "ok"),
            ping_fn=_ping,
        )
        assert len(pings) == 1
        # Within 55m -> no second ping
        hc.run_checks(
            repo,
            env_file,
            now_epoch=now + 60 + 30 * 60,
            docker_bin=str(dock),
            app_url=srv_ok.url,
            ollama_url=srv_ok.url,
            ollama_log_path=tmp_path / "no.log",
            send_webhook_fn=lambda _u, _m: (True, "ok"),
            ping_fn=_ping,
        )
        assert len(pings) == 1
        # After 56m -> second ping sent
        hc.run_checks(
            repo,
            env_file,
            now_epoch=now + 60 + 56 * 60,
            docker_bin=str(dock),
            app_url=srv_ok.url,
            ollama_url=srv_ok.url,
            ollama_log_path=tmp_path / "no.log",
            send_webhook_fn=lambda _u, _m: (True, "ok"),
            ping_fn=_ping,
        )
        assert len(pings) == 2
        # Ping URL must never leak into checks.json
        state_text = (repo / "data" / "host_watchdog" / "checks.json").read_text(encoding="utf-8")
        assert "hc-ping.example" not in state_text
    finally:
        srv_ok.close()


def test_log_trim_keeps_inode(tmp_path: Path) -> None:
    log = tmp_path / "kuebiko-test.log"
    payload = b"A" * 500 + b"TAIL-MARKER-1234567890"
    log.write_bytes(payload)
    inode_before = log.stat().st_ino

    # Under threshold -> untouched
    assert not hc.trim_log_in_place(log, max_bytes=1000, keep_bytes=100)
    assert log.stat().st_ino == inode_before
    assert log.read_bytes() == payload

    # Over threshold -> trimmed in place keeping tail bytes and exact same inode
    assert hc.trim_log_in_place(log, max_bytes=100, keep_bytes=50)
    assert log.stat().st_ino == inode_before
    trimmed = log.read_bytes()
    assert len(trimmed) == 50
    assert trimmed.endswith(b"TAIL-MARKER-1234567890")


def test_build_host_line_summarizes_checks(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from src.ui.services.source_health import build_host_line

    now = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    now_ep = int(now.timestamp())
    p = tmp_path / "checks.json"

    # Missing file -> warning
    line_missing = build_host_line(checks_path=p, now=now)
    assert line_missing is not None and "⚠️" in line_missing

    # Stale (>30m) -> warning
    p.write_text(json.dumps({"checked_at_epoch": now_ep - 3600, "checks": {}}), encoding="utf-8")
    line_stale = build_host_line(checks_path=p, now=now)
    assert line_stale is not None and "更新停止" in line_stale

    # Healthy -> normal
    p.write_text(
        json.dumps(
            {
                "checked_at_epoch": now_ep - 60,
                "checks": {"docker": {"status": "ok"}, "disk": {"status": "ok"}},
            }
        ),
        encoding="utf-8",
    )
    assert build_host_line(checks_path=p, now=now) == "ホスト監視: 正常"

    # Warn/fail -> listed with warning mark
    p.write_text(
        json.dumps(
            {
                "checked_at_epoch": now_ep - 60,
                "checks": {
                    "docker": {"status": "ok"},
                    "disk": {"status": "warn"},
                    "backup": {"status": "fail"},
                },
            }
        ),
        encoding="utf-8",
    )
    line_bad = build_host_line(checks_path=p, now=now)
    assert (
        line_bad is not None
        and "⚠️" in line_bad
        and "disk=warn" in line_bad
        and "backup=fail" in line_bad
    )
