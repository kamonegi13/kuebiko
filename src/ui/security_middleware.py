"""HTTP セキュリティ境界ミドルウェア・レート制限・WebSocket Origin 検証 (Step B1)。

- 純粋な ASGI 実装により SSE (/stream) やストリーミング応答を一切バッファしない。
- Same-Origin CSRF 検証: POST/PUT/PATCH/DELETE で ``Origin: null``・``Sec-Fetch-Site: cross-site``・
  非同一オリジンを 403 拒否する (Origin 非付与のローカル CLI curl は通過)。
- ベースライン安全ヘッダ: ``X-Content-Type-Options: nosniff``・``Referrer-Policy``・
  ``Permissions-Policy``・``X-Frame-Options: DENY`` (応答側が既に設定した
  ``/api/v1/sources/proxy_page`` の ``SAMEORIGIN`` 等は上書きしない)。
- Host 許可リスト: full は ``FULL_ALLOWED_HOSTS``、readonly は環境変数
  ``ALLOWED_HOSTS`` / ``PUBLIC_SITE_URL`` / ``PUBLIC_SITE_ORIGIN`` が設定されている場合のみ
  ``TrustedHostMiddleware`` を強制する。
"""

from __future__ import annotations

import json
import re
import secrets
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from urllib.parse import urlparse

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.tools import env

_WRITE_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_VITE_DEV_ORIGINS: frozenset[str] = frozenset({"http://localhost:5173", "http://127.0.0.1:5173"})

_PROXY_PAGE_PATH = "/api/v1/sources/proxy_page"
_SAFE_HOST_RE = re.compile(r"^[a-zA-Z0-9._:\[\]-]+$")

_BASELINE_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
)


def build_csp_report_only_header(nonce: str, host: str = "") -> str:
    """Step B3 (フェーズ 1): per-request nonce 付き Content-Security-Policy-Report-Only を組む。"""
    connect_parts = ["'self'"]
    clean_host = host.strip()
    if clean_host and _SAFE_HOST_RE.match(clean_host):
        connect_parts.append(f"ws://{clean_host}")
        connect_parts.append(f"wss://{clean_host}")
    directives = (
        "default-src 'self'",
        f"script-src 'self' 'nonce-{nonce}'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com data:",
        "img-src 'self' data:",
        f"connect-src {' '.join(connect_parts)}",
        "frame-src 'self'",
        "frame-ancestors 'none'",
        "object-src 'none'",
        "base-uri 'self'",
    )
    return "; ".join(directives)


def _header_value(headers: Sequence[tuple[bytes, bytes]], name: bytes) -> str:
    for k, v in headers:
        if k.lower() == name:
            return v.decode("latin-1").strip()
    return ""


def _vite_dev_enabled() -> bool:
    return env.flag("VITE_DEV_ORIGIN", "0").strip().lower() in ("1", "true", "yes", "on")


def _parse_origin_netloc(origin: str) -> tuple[str, str] | None:
    """``http(s)://host[:port]`` を ``(scheme, netloc_lower)`` に分解する。不正なら None。"""
    raw = origin.strip()
    if not raw or raw.lower() == "null":
        return None
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        return None
    if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
        return None
    return parsed.scheme.lower(), parsed.netloc.lower()


def _origin_matches_host(origin: str, host_header: str) -> bool:
    """Origin の netloc が Host ヘッダ (または許可開発オリジン) と一致するか判定する。"""
    parsed = _parse_origin_netloc(origin)
    if parsed is None:
        return False
    _, netloc = parsed
    if _vite_dev_enabled() and origin.strip().lower() in _VITE_DEV_ORIGINS:
        return True
    host_norm = host_header.strip().lower()
    if not host_norm:
        return False
    if netloc == host_norm:
        return True
    # デフォルトポート (80/443) 省略差のみ吸収する
    origin_host = urlparse(origin).hostname or ""
    host_only = host_norm.split(":", 1)[0]
    if origin_host.lower() != host_only:
        return False
    scheme = parsed[0]
    default_port = "443" if scheme == "https" else "80"
    norm_netloc = netloc if ":" in netloc else f"{netloc}:{default_port}"
    norm_host = host_norm if ":" in host_norm else f"{host_norm}:{default_port}"
    return norm_netloc == norm_host


def check_csrf_headers(headers: Sequence[tuple[bytes, bytes]]) -> str | None:
    """状態変更リクエストの CSRF ヘッダを検証する。拒否理由を返す (許可時は None)。"""
    sec_fetch_site = _header_value(headers, b"sec-fetch-site").lower()
    if sec_fetch_site == "cross-site":
        return "cross-site request blocked"

    origin = _header_value(headers, b"origin")
    if origin:
        if origin.lower() == "null":
            return "null origin blocked"
        host = _header_value(headers, b"host")
        if not _origin_matches_host(origin, host):
            return "origin mismatch"
    return None


def is_allowed_ws_origin(
    headers: Mapping[str, str],
    allowed_hosts: Sequence[str],
) -> bool:
    """WebSocket ハンドシェイクの Origin を検証する (Origin 非付与の CLI/TestClient は許可)。"""
    origin = ""
    for k, v in headers.items():
        if k.lower() == "origin":
            origin = v.strip()
            break
    if not origin:
        return True
    parsed = _parse_origin_netloc(origin)
    if parsed is None:
        return False
    if _vite_dev_enabled() and origin.lower() in _VITE_DEV_ORIGINS:
        return True
    hostname = (urlparse(origin).hostname or "").lower()
    allowed = {h.strip().lower() for h in allowed_hosts if h.strip()}
    return hostname in allowed


def _read_tunnel_hosts() -> list[str]:
    """mobile_tunnel 契約ファイル (.mobile_tunnel_hostname / .mobile_tunnel_url) から読む。"""
    from src.tools import mobile_tunnel_files as mtf

    out: list[str] = []
    # env 経由の明示指定 (tests / compose) と契約ファイルの両方を解決する
    raw_env = env.flag("CLOUDFLARE_TUNNEL_HOSTNAME", "").strip()
    if raw_env:
        norm = (
            raw_env.removeprefix("https://")
            .removeprefix("http://")
            .split("/", 1)[0]
            .strip()
            .lower()
        )
        if norm:
            out.append(norm)
    hn = mtf.read_hostname()
    if hn:
        out.append(hn.lower())
    url_raw = mtf._read_text(mtf.URL_FILE)  # noqa: SLF001
    if url_raw:
        parsed = urlparse(url_raw)
        if parsed.hostname:
            out.append(parsed.hostname.lower())
    return out


def resolve_readonly_allowed_hosts() -> list[str] | None:
    """readonly 用の Host 許可リストを環境変数・tunnel 契約ファイルから導く。未設定なら None。"""
    hosts: list[str] = []
    raw_list = env.flag("ALLOWED_HOSTS", "").strip()
    if raw_list:
        hosts.extend(h.strip().lower() for h in raw_list.split(",") if h.strip())
    for h in _read_tunnel_hosts():
        if h not in hosts:
            hosts.append(h)
    for key in ("PUBLIC_SITE_URL", "PUBLIC_SITE_ORIGIN"):
        val = env.flag(key, "").strip()
        if val:
            parsed = urlparse(val)
            if parsed.hostname and parsed.hostname.lower() not in hosts:
                hosts.append(parsed.hostname.lower())
    if not hosts:
        return None
    for local in ("127.0.0.1", "localhost", "readonly", "testserver"):
        if local not in hosts:
            hosts.append(local)
    return hosts


class SecurityHeadersAndCsrfMiddleware:
    """純粋 ASGI ミドルウェア: ベースライン安全ヘッダ + Same-Origin CSRF 検証。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        req_headers: Sequence[tuple[bytes, bytes]] = scope.get("headers") or ()
        path = str(scope.get("path", ""))
        nonce = secrets.token_urlsafe(16)
        state = scope.get("state")
        if not isinstance(state, dict):
            state = {}
            scope["state"] = state
        state["csp_nonce"] = nonce
        host = _header_value(req_headers, b"host")

        method = str(scope.get("method", "GET")).upper()
        if method in _WRITE_METHODS:
            reason = check_csrf_headers(req_headers)
            if reason is not None:
                body = json.dumps(
                    {
                        "detail": f"CSRF check failed: {reason}",
                        "method": method,
                        "path": path,
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode("ascii")),
                            *_BASELINE_HEADERS,
                            (b"x-frame-options", b"DENY"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return

        async def _send_with_headers(message: Message) -> None:
            if message.get("type") == "http.response.start":
                raw_headers = list(message.get("headers") or [])
                existing = {k.lower() for k, _ in raw_headers}
                for name, value in _BASELINE_HEADERS:
                    if name not in existing:
                        raw_headers.append((name, value))
                if b"x-frame-options" not in existing:
                    raw_headers.append((b"x-frame-options", b"DENY"))
                if (
                    path != _PROXY_PAGE_PATH
                    and b"content-security-policy" not in existing
                    and b"content-security-policy-report-only" not in existing
                ):
                    csp_val = build_csp_report_only_header(nonce, host).encode("ascii")
                    raw_headers.append((b"content-security-policy-report-only", csp_val))
                message = {**message, "headers": raw_headers}
            await send(message)

        await self.app(scope, receive, _send_with_headers)


class SlidingWindowRateLimiter:
    """インメモリ・スライディングウィンドウ方式のレート制限器 (Step B1)。"""

    def __init__(
        self,
        *,
        window_seconds: float = 60.0,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._window = window_seconds
        self._now = now
        self._events: dict[tuple[str, str], deque[float]] = {}

    def check(self, bucket: str, subject: str, limit: int) -> tuple[bool, int]:
        """許可なら ``(True, 0)``、超過なら ``(False, retry_after_sec)`` を返す。"""
        now = self._now()
        cutoff = now - self._window
        key = (bucket, subject)
        dq = self._events.get(key)
        if dq is None:
            dq = deque()
            self._events[key] = dq
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit:
            retry_after = max(1, int(self._window - (now - dq[0])) + 1)
            return False, retry_after
        dq.append(now)
        return True, 0

    def reset(self) -> None:
        self._events.clear()


def install_security_middlewares(
    app: FastAPI,
    read_only: bool,
    full_allowed_hosts: Sequence[str],
) -> None:
    """Host 許可リストとベースライン安全ヘッダ / CSRF ミドルウェアを登録する。"""
    app.add_middleware(SecurityHeadersAndCsrfMiddleware)
    if not read_only:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(full_allowed_hosts))
    else:
        ro_hosts = resolve_readonly_allowed_hosts()
        if ro_hosts is not None:
            app.add_middleware(TrustedHostMiddleware, allowed_hosts=ro_hosts)
