"""Tests for TrustedHostMiddleware on write instance and bridge (HO-18)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.ui import app as ui_app

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import claude_code_bridge as bridge  # noqa: E402


def test_full_rejects_docker_internal_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui_app, "READ_ONLY_FLAG", False)
    client = TestClient(ui_app.create_app())
    resp = client.get("/api/health", headers={"host": "host.docker.internal:8001"})
    assert resp.status_code == 400


def test_full_accepts_proxy_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui_app, "READ_ONLY_FLAG", False)
    client = TestClient(ui_app.create_app())
    for host in ("kuebiko:8000", "127.0.0.1:8001", "localhost:8001", "testserver"):
        resp = client.get("/api/health", headers={"host": host})
        assert resp.status_code == 200, f"failed for host={host}"


def test_readonly_has_no_host_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui_app, "READ_ONLY_FLAG", True)
    client = TestClient(ui_app.create_app())
    for host in ("public.example.invalid", "host.docker.internal:8002"):
        resp = client.get("/api/health", headers={"host": host})
        assert resp.status_code == 200, f"failed for host={host}"


def test_bridge_host_filter_for_loopback_and_sidecar() -> None:
    loopback_app = FastAPI()

    @loopback_app.get("/ping")
    def _ping() -> dict[str, bool]:
        return {"ok": True}

    bridge.configure_trusted_hosts(loopback_app, "127.0.0.1")
    c_loop = TestClient(loopback_app)
    assert c_loop.get("/ping", headers={"host": "127.0.0.1:8010"}).status_code == 200
    assert c_loop.get("/ping", headers={"host": "localhost:8010"}).status_code == 200
    assert c_loop.get("/ping", headers={"host": "host.docker.internal:8010"}).status_code == 400

    sidecar_app = FastAPI()

    @sidecar_app.get("/ping")
    def _ping2() -> dict[str, bool]:
        return {"ok": True}

    bridge.configure_trusted_hosts(sidecar_app, "0.0.0.0")
    c_side = TestClient(sidecar_app)
    assert c_side.get("/ping", headers={"host": "claude-bridge:8010"}).status_code == 200
    assert c_side.get("/ping", headers={"host": "127.0.0.1:8010"}).status_code == 200
    assert c_side.get("/ping", headers={"host": "host.docker.internal:8010"}).status_code == 400
