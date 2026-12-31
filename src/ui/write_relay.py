"""readonly → full 間の狭域中継サイドカー (Step B2a / C4・H9)。

``readonly`` と ``kuebiko`` (full) が Docker ネットワークを一切共有しない構成の中継点。
以下の許可 4 経路のみを ``kuebiko:8000`` へ転送し、その他の全管理 API
(``/api/v1/model-tiers``・``/api/v1/files/*``・``/api/v1/channels`` 等) を物理遮断する:

- ``POST /api/v1/jobs/{job_id}/run`` (job_id 文字種制限)
- ``POST /api/v1/assistant/chat`` (body を許可フィールドのみ再構成し ``model`` を除去)
- ``POST /api/v1/articles/{article_id}/translate`` (raw_path 保持・非同期 202 対応)
- ``GET  /api/v1/articles/{article_id}/translate/status`` (非同期翻訳ポーリング)

起動例: ``uvicorn src.ui.write_relay:app --host 0.0.0.0 --port 8009``
"""

from __future__ import annotations

import hmac
import json
import re
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.logging_config import get_logger
from src.tools import env

_log = get_logger(__name__)

_DEFAULT_UPSTREAM = "http://kuebiko:8000"
_JOB_RUN_RE = re.compile(r"^/api/v1/jobs/[A-Za-z0-9._-]{1,64}/run$")
_TRANSLATE_POST_RE = re.compile(r"^/api/v1/articles/.+/translate$")
_TRANSLATE_STATUS_RE = re.compile(r"^/api/v1/articles/.+/translate/status$")

_SECRET_HEADER = "x-internal-proxy-secret"
_TIMEOUT_JOB_RUN = 30.0
_TIMEOUT_CHAT = 120.0
_TIMEOUT_TRANSLATE = 60.0
_TIMEOUT_STATUS = 15.0


def sanitize_chat_payload(raw_body: bytes) -> bytes:
    """分析チャット POST の body から許可フィールドのみ抽出し ``model`` を完全除去する。"""
    if not raw_body:
        return b""
    try:
        data = json.loads(raw_body)
    except ValueError:
        return raw_body
    if not isinstance(data, dict):
        return raw_body
    clean: dict[str, Any] = {}
    if "message" in data:
        clean["message"] = data["message"]
    if "history" in data and isinstance(data["history"], list):
        clean["history"] = data["history"]
    return json.dumps(clean, ensure_ascii=False).encode("utf-8")


def resolve_relay_route(method: str, path: str) -> tuple[str, float] | None:
    """許可 4 経路なら ``(label, timeout_seconds)`` を返す。それ以外は None。"""
    m = method.upper()
    if m == "POST" and _JOB_RUN_RE.match(path):
        return ("job_run", _TIMEOUT_JOB_RUN)
    if m == "POST" and path == "/api/v1/assistant/chat":
        return ("assistant_chat", _TIMEOUT_CHAT)
    if m == "POST" and _TRANSLATE_POST_RE.match(path):
        return ("article_translate", _TIMEOUT_TRANSLATE)
    if m == "GET" and _TRANSLATE_STATUS_RE.match(path):
        return ("article_translate_status", _TIMEOUT_STATUS)
    return None


def _upstream_raw_path(request: Request) -> str:
    raw_path = request.scope.get("raw_path")
    if isinstance(raw_path, (bytes, bytearray)) and raw_path:
        return raw_path.decode("ascii", errors="strict")
    return request.url.path


def create_relay_app() -> FastAPI:
    relay = FastAPI(title="Kuebiko Write Relay", docs_url=None, redoc_url=None, openapi_url=None)

    @relay.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @relay.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def relay_request(request: Request, full_path: str) -> JSONResponse:
        _ = full_path
        path = request.url.path
        route = resolve_relay_route(request.method, path)
        if route is None:
            return JSONResponse(status_code=403, content={"detail": "relay: route not allowed"})

        expected_secret = env.flag("INTERNAL_PROXY_SECRET", "").strip()
        if expected_secret:
            provided = request.headers.get(_SECRET_HEADER, "")
            if not hmac.compare_digest(provided, expected_secret):
                _log.warning("write_relay_secret_rejected", path=path)
                return JSONResponse(status_code=403, content={"detail": "relay: unauthorized"})

        label, timeout = route
        body = await request.body()
        if label == "assistant_chat":
            body = sanitize_chat_payload(body)

        # 外部由来の Cookie / Cf-Access-* / Origin / X-Forwarded-* / X-Kuebiko-* / X-Internal-*
        # は一切転送せず、Content-Type と Accept のみ通す。
        headers = {
            k: v for k, v in request.headers.items() if k.lower() in ("content-type", "accept")
        }
        base = env.flag("FULL_INSTANCE_URL", _DEFAULT_UPSTREAM).rstrip("/")
        raw_path = _upstream_raw_path(request)
        params = dict(request.query_params)
        if label == "article_translate" and "async_mode" not in params:
            params["async_mode"] = "1"

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                res = await client.request(
                    request.method,
                    f"{base}{raw_path}",
                    params=params or None,
                    content=body or None,
                    headers=headers,
                )
            payload: Any = res.json() if res.content else None
        except Exception as e:  # noqa: BLE001
            _log.warning("write_relay_upstream_failed", label=label, path=path, error=str(e))
            return JSONResponse(
                status_code=502,
                content={"detail": "relay: upstream full instance unreachable"},
            )
        return JSONResponse(status_code=res.status_code, content=payload)

    return relay


app = create_relay_app()
