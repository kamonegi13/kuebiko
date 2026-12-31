"""Step B1 セキュリティミドルウェア・CSRF・レート制限・WebSocket Origin・監査拒否テスト。"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient

from src.ui.read_only_policy import (
    build_read_only_middleware,
    reset_tier1_rate_limiter,
)
from src.ui.security_middleware import (
    SecurityHeadersAndCsrfMiddleware,
    SlidingWindowRateLimiter,
    check_csrf_headers,
    is_allowed_ws_origin,
    resolve_readonly_allowed_hosts,
)
from src.ui.services.cf_access import AccessConfig, AccessVerifier, Identity


class TestCsrfHeaders:
    def test_allows_missing_origin_for_cli_curl(self) -> None:
        assert check_csrf_headers([(b"host", b"127.0.0.1:8001")]) is None

    def test_allows_same_origin(self) -> None:
        headers = [(b"host", b"127.0.0.1:8001"), (b"origin", b"http://127.0.0.1:8001")]
        assert check_csrf_headers(headers) is None

    def test_rejects_null_origin(self) -> None:
        headers = [(b"host", b"127.0.0.1:8001"), (b"origin", b"null")]
        assert check_csrf_headers(headers) == "null origin blocked"

    def test_rejects_cross_site_sec_fetch_site(self) -> None:
        headers = [(b"host", b"127.0.0.1:8001"), (b"sec-fetch-site", b"cross-site")]
        assert check_csrf_headers(headers) == "cross-site request blocked"

    def test_rejects_mismatched_origin(self) -> None:
        headers = [(b"host", b"127.0.0.1:8001"), (b"origin", b"https://evil.example")]
        assert check_csrf_headers(headers) == "origin mismatch"

    def test_vite_dev_origin_allowed_only_when_flag_enabled(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        headers = [(b"host", b"127.0.0.1:8001"), (b"origin", b"http://localhost:5173")]
        monkeypatch.delenv("VITE_DEV_ORIGIN", raising=False)
        assert check_csrf_headers(headers) == "origin mismatch"
        monkeypatch.setenv("VITE_DEV_ORIGIN", "1")
        assert check_csrf_headers(headers) is None


class TestSecurityHeadersMiddleware:
    def test_adds_baseline_headers_without_clobbering_sameorigin(self) -> None:
        app = FastAPI()
        app.add_middleware(SecurityHeadersAndCsrfMiddleware)

        @app.get("/normal")
        async def normal() -> dict[str, str]:
            return {"ok": "1"}

        @app.get("/proxy")
        async def proxy() -> HTMLResponse:
            return HTMLResponse("<p>hi</p>", headers={"X-Frame-Options": "SAMEORIGIN"})

        @app.post("/mutate")
        async def mutate() -> dict[str, str]:
            return {"ok": "1"}

        client = TestClient(app)
        r1 = client.get("/normal")
        assert r1.headers["x-content-type-options"] == "nosniff"
        assert r1.headers["x-frame-options"] == "DENY"
        assert r1.headers["referrer-policy"] == "strict-origin-when-cross-origin"

        # proxy_page が設定した SAMEORIGIN は上書きしない
        r2 = client.get("/proxy")
        assert r2.headers["x-frame-options"] == "SAMEORIGIN"

        # Cross-origin POST は 403
        r3 = client.post("/mutate", headers={"Origin": "https://evil.example"})
        assert r3.status_code == 403
        r4 = client.post("/mutate", headers={"Origin": "null"})
        assert r4.status_code == 403


class TestWsOriginAndReadonlyHosts:
    def test_ws_origin_validation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("VITE_DEV_ORIGIN", raising=False)
        allowed = ("127.0.0.1", "localhost", "kuebiko", "testserver")
        assert is_allowed_ws_origin({}, allowed) is True
        assert is_allowed_ws_origin({"Origin": "http://127.0.0.1:8001"}, allowed) is True
        assert is_allowed_ws_origin({"Origin": "null"}, allowed) is False
        assert is_allowed_ws_origin({"Origin": "https://evil.example"}, allowed) is False

    def test_resolve_readonly_allowed_hosts(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
        monkeypatch.delenv("PUBLIC_SITE_URL", raising=False)
        monkeypatch.delenv("PUBLIC_SITE_ORIGIN", raising=False)
        assert resolve_readonly_allowed_hosts() is None
        monkeypatch.setenv("PUBLIC_SITE_URL", "https://news.example.com/news")
        hosts = resolve_readonly_allowed_hosts()
        assert hosts is not None
        assert "news.example.com" in hosts
        assert "readonly" in hosts


class TestTier1AuditFailureAndRateLimit:
    def test_sliding_window_rate_limiter(self) -> None:
        clock = [100.0]
        rl = SlidingWindowRateLimiter(window_seconds=60.0, now=lambda: clock[0])
        assert rl.check("chat", "sub1", 2)[0] is True
        assert rl.check("chat", "sub1", 2)[0] is True
        ok, retry = rl.check("chat", "sub1", 2)
        assert ok is False
        assert retry >= 1
        clock[0] += 61.0
        assert rl.check("chat", "sub1", 2)[0] is True

    def test_tier1_write_rejects_503_when_audit_persist_fails_and_rate_limits(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.ui import read_only_policy as rop

        reset_tier1_rate_limiter()

        class _FakeVerifier(AccessVerifier):
            def __init__(self) -> None:
                super().__init__(AccessConfig(team_domain="t", aud="a"))

            async def verify(self, token: str) -> Identity | None:
                return Identity(subject="op-1", email="op@example.com") if token == "ok" else None

        app = FastAPI()
        app.middleware("http")(build_read_only_middleware(_FakeVerifier()))

        @app.post("/api/v1/assistant/chat")
        async def chat() -> dict[str, str]:
            return {"answer": "ok"}

        client = TestClient(app)

        # L3: 監査記録失敗時は 503 で拒否
        monkeypatch.setattr(rop, "_record_audit", lambda *a, **kw: False)
        r_fail = client.post(
            "/api/v1/assistant/chat",
            json={"message": "hi"},
            headers={"Cf-Access-Jwt-Assertion": "ok"},
        )
        assert r_fail.status_code == 503

        # 正常記録時は 200 (write-relay 転送)、かつレート制限 (10/min) 超過で 429
        from fastapi.responses import JSONResponse

        async def _fake_proxy(*a: Any, **kw: Any) -> JSONResponse:
            return JSONResponse({"answer": "ok"})

        monkeypatch.setattr(rop, "_proxy_write", _fake_proxy)
        reset_tier1_rate_limiter()
        recorded: list[tuple[str, str]] = []

        def _ok_audit(req: Any, *, event: str, subject_hash: str = "", detail: str = "") -> bool:
            recorded.append((event, detail))
            return True

        monkeypatch.setattr(rop, "_record_audit", _ok_audit)
        for _ in range(10):
            r = client.post(
                "/api/v1/assistant/chat",
                json={"message": "hi"},
                headers={"Cf-Access-Jwt-Assertion": "ok"},
            )
            assert r.status_code == 200
        r_429 = client.post(
            "/api/v1/assistant/chat",
            json={"message": "hi"},
            headers={"Cf-Access-Jwt-Assertion": "ok"},
        )
        assert r_429.status_code == 429
        assert "retry-after" in r_429.headers
        assert len(recorded) == 10
        assert recorded[0] == ("tier1_write", "/api/v1/assistant/chat")
        reset_tier1_rate_limiter()
