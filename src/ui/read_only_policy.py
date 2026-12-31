"""readonly instance (公開 kuebiko.example) の遮断ポリシー (SSoT)。

3 層の到達範囲を 1 箇所で決める (2026-08-01 Tier1 認証を追加):

- **Tier0 匿名**: ``PUBLIC_GET_ALLOWLIST`` にある path の GET と SPA (default-deny)。既定の公開面。
- **Tier1 認証済み** (Cloudflare Access): ``PUBLIC_GET_ALLOWLIST`` 外の運用系 read API
  (ジョブ計画 / 設定 / プロンプト / ルーティング / レビューキュー等) の閲覧と、
  遠隔許可の 3 経路のみ (ジョブの即時実行 ``POST /api/v1/jobs/{id}/run``・
  分析チャット ``POST /api/v1/assistant/chat``・記事翻訳
  ``POST /api/v1/articles/{id}/translate``)。
- **Tier2 ローカル専用**: 上記以外のすべての write (``src/ui/write_policy.py`` で分類)。
  認証の有無に関わらず 403 と監査記録 (``event="rejected"``)。

readonly コンテナは scheduler を持たず config/prompts/.env を :ro で持つため、
**ジョブの即時実行は full instance へ HTTP proxy する** (実行主体は full のまま =
AGENTS.md §12 の「公開しているプロセスが write を持たない」構造を保つ)。
"""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from fastapi import Request
from fastapi.responses import JSONResponse

from src.tools import env
from src.ui.security_middleware import SlidingWindowRateLimiter
from src.ui.services.cf_access import AccessVerifier, Identity, extract_access_token
from src.ui.write_policy import WriteClass, classify
from src.ui.write_relay import sanitize_chat_payload

_log = structlog.get_logger(__name__)

WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")

# read-only instance で例外的に許可する POST (2026-07-19 ユーザー判断)。
# 分析チャットは決定論 read-only ツール + 語彙固定 (injection 主防御) で状態を変更しない。
# Access 設定後は Tier1 (認証済みのみ) に格上げされる — 匿名の LLM 資源消費を防ぐため。
_POST_ALLOWLIST: tuple[str, ...] = ("/api/v1/assistant/chat",)

# 匿名 (Tier0) が読める API の **allowlist**。ここに無い /api/ の GET はすべて 403。
#
# 2026-08-25 に denylist (既定は許可) から反転した。denylist 方式では **書き忘れが
# そのまま露出**になり、実際に `GET /api/v1/notes` (分析者の所見) が公開面から匿名で
# 読めていた。反転前の実測では 98 個の GET API のうち **67 個が匿名で読め**、PIR
# (収集関心の定義)・取込履歴・購読ソース構成・Grok アカウント状態・LLM を消費する
# 精密検索まで含まれていた。公開面は default-deny でなければ守れない。
#
# 追加するときは「未認証の第三者に見せてよいか」だけで判断すること。運用者は
# Cloudflare Access で認証すれば従来どおり全 GET を読める (Tier1)。
PUBLIC_GET_ALLOWLIST: tuple[str, ...] = (
    # 死活 (監視が叩く)
    "/api/health",
    # SPA が起動時に読む最小限: 認証状態と表示ラベル
    "/api/v1/runtime-flags",
    "/api/v1/vocabularies",
    # 公開ニュース (kuebiko が生成した事象ニュース。出典必須・原記事本文は返さない)
    "/api/v1/public/news",
)

# 運用系 read API の例: 新しい運用系 read API を足すときは、ここに入れるべきでないことを
# 1 行で記録する (「書き忘れて露出した」のか「意図して出していない」のかを後から判別できるように)。
#
# GET /api/v1/routing-v2-shadow/summary (2026-10-10、M3b 段1) は意図的に
# ここへ追加しない。記事 id・投稿先の食い違いを含む運用系の観察データのため (default-deny)。
#
# GET /api/v1/llm-usage/local-summary (2026-10-29、P0-16) も同様に追加しない。
# step 別のモデル割当・負荷を含む運用系の観察データのため (default-deny)。
#
# GET /api/v1/health-findings (M3) も同様に追加しない。未解消の運用異常・確認メモを含む
# 運用系データのため (default-deny)。POST /api/v1/health-findings/{ack,resolve} も
# write_policy.py で local_only (Tier2) としている。

# Tier1 の唯一の proxy 対象 write: ジョブ即時実行。job_id の文字種を絞り、proxy 先で別
# endpoint に化けないよう完全一致で判定する (path traversal / endpoint すり替えの排除)。
_TRIGGER_PATH_RE = re.compile(r"^/api/v1/jobs/[A-Za-z0-9._-]{1,64}/run$")
_TRANSLATE_POST_RE = re.compile(r"^/api/v1/articles/.+/translate$")
_TRANSLATE_STATUS_RE = re.compile(r"^/api/v1/articles/.+/translate/status$")

_PROXY_TIMEOUT_SECONDS = 30.0
_CHAT_PROXY_TIMEOUT_SECONDS = 120.0
_TRANSLATE_PROXY_TIMEOUT_SECONDS = 60.0
_STATUS_PROXY_TIMEOUT_SECONDS = 15.0
_DEFAULT_FULL_INSTANCE_URL = "http://kuebiko:8000"

# Step B1: Tier1 write のスライディングウィンドウ・レート制限 (req / 60s)
_RATE_LIMIT_CHAT_PER_MIN = 10
_RATE_LIMIT_TRANSLATE_PER_MIN = 15
_RATE_LIMIT_JOB_RUN_PER_MIN = 6

_tier1_rate_limiter = SlidingWindowRateLimiter(window_seconds=60.0)


def reset_tier1_rate_limiter() -> None:
    """テスト用: インメモリレート制限カウンタを初期化する。"""
    _tier1_rate_limiter.reset()


def _rate_limit_rule(path: str) -> tuple[str, int] | None:
    if is_job_trigger_path(path):
        return ("job_run", _RATE_LIMIT_JOB_RUN_PER_MIN)
    if path in _POST_ALLOWLIST:
        return ("assistant_chat", _RATE_LIMIT_CHAT_PER_MIN)
    if path.startswith("/api/v1/articles/") and path.endswith("/translate"):
        return ("article_translate", _RATE_LIMIT_TRANSLATE_PER_MIN)
    return None


def is_read_only_allowed_post(path: str) -> bool:
    """readonly instance でも通す POST か判定する。

    記事本文のオンデマンド翻訳 (2026-07-25 ユーザー判断) はモバイル閲覧が主用途
    のため許可する。write は body_ja 1 列のキャッシュ upsert のみ。
    """
    if path in _POST_ALLOWLIST:
        return True
    return path.startswith("/api/v1/articles/") and path.endswith("/translate")


# ``/api/`` 以外で匿名に開く入口 (境界一致)。SPA は /app 配下、認証導線は /auth と /logout、
# 静的資産は /static。ここに無い非 API 経路 (旧 HTMX の /runs・/history 等) は 403。
PUBLIC_NON_API_PREFIXES: tuple[str, ...] = ("/app", "/auth", "/static")
PUBLIC_NON_API_EXACT: frozenset[str] = frozenset({"/", "/logout"})


def is_public_get(path: str) -> bool:
    """匿名 (Tier0) が読める GET か判定する (境界一致: prefix そのもの or prefix/)。

    ``/api/`` 以外も **default-deny** (2026-12-09)。以前は「SPA の shell を弾くと公開サイトが
    出ない」ため ``/api/`` 以外を無条件に通していたが、旧 HTMX 時代の経路
    (``/runs/{id}/log`` など、実行ログの全文 237KB) が匿名で読めていた。公開してよい入口
    (SPA・認証導線・静的資産) だけを ``PUBLIC_NON_API_*`` で許可する。
    """
    if not path.startswith("/api/"):
        return path in PUBLIC_NON_API_EXACT or any(
            path == p or path.startswith(f"{p}/") for p in PUBLIC_NON_API_PREFIXES
        )
    return any(path == p or path.startswith(f"{p}/") for p in PUBLIC_GET_ALLOWLIST)


def is_read_only_blocked_get(path: str) -> bool:
    """匿名では遮断する GET か判定する (allowlist の否定)。"""
    return not is_public_get(path)


def is_job_trigger_path(path: str) -> bool:
    """Tier1 で許可するジョブ即時実行の path か判定する。"""
    return bool(_TRIGGER_PATH_RE.match(path))


def is_translate_post_path(path: str) -> bool:
    return bool(_TRANSLATE_POST_RE.match(path))


def is_translate_status_path(path: str) -> bool:
    return bool(_TRANSLATE_STATUS_RE.match(path))


def request_auth_state(request: Request) -> tuple[bool, bool]:
    """(authenticated, auth_available) を返す。

    middleware 未登録の full instance では常に (False, False) — full は 127.0.0.1
    バインドのローカル専用で認証の概念を持たない。
    """
    authenticated = bool(getattr(request.state, "authenticated", False))
    auth_available = bool(getattr(request.state, "auth_available", False))
    return authenticated, auth_available


def _forbidden(detail: str, request: Request) -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={"detail": detail, "method": request.method, "path": request.url.path},
    )


# ---------- 認証の監査証跡 (2026-08-02) ----------
#
# 成功・失敗の**両方**を残す。従来は失敗 (access_jwt_rejected) しかログに出さず、
# 「認証層が使われている」と「一度も使われていない」を区別できなかった
# (実測 2026-08-02: 実際にはログイン運用されていたのに、失敗ログ 0 件を根拠に
# 「未使用」と誤判定した)。**成功を記録しない監視は、沈黙の意味を決められない**。
#
# 保存先は DB (access_audit) — stdout はデプロイ (コンテナ再作成) とログローテーションで
# 消えるため監査証跡にならない (同日、再作成で 40 時間分の証跡を実際に失った)。
# §4 により **email は保存しない**。識別は subject の SHA-256 先頭 12 桁のみ。

# 認証済み read の記録間隔。1 画面が多数の API を呼ぶため毎回記録すると証跡が
# 埋もれる。同一 subject はこの間隔で 1 行に畳む (write と失敗は常に記録)。
_AUTH_AUDIT_INTERVAL_SECONDS = 600.0

_last_auth_audit: dict[str, float] = {}


def _client_meta(request: Request) -> tuple[str, str]:
    """(client_ip, country)。Cloudflare 経由なので CF ヘッダを優先する。"""
    ip = request.headers.get("Cf-Connecting-Ip") or (request.client.host if request.client else "")
    return ip, request.headers.get("Cf-Ipcountry", "")


def _record_audit(
    request: Request,
    *,
    event: str,
    subject_hash: str = "",
    detail: str = "",
) -> bool:
    """監査証跡を stdout と DB の両方へ残す。DB 書込成功なら True、失敗なら False。"""
    client_ip, country = _client_meta(request)
    _log.info(
        f"access_{event}",
        subject=subject_hash,
        method=request.method,
        path=request.url.path,
        client_ip=client_ip,
        country=country,
        detail=detail,
    )
    try:
        from src.storage.run_history import RunHistoryRepository

        RunHistoryRepository().record_access_audit(
            event=event,
            subject_hash=subject_hash,
            method=request.method,
            path=request.url.path,
            client_ip=client_ip,
            country=country,
            detail=detail,
        )
        return True
    except Exception as e:  # noqa: BLE001 — 呼び出し元 (read=継続 / Tier1 write=503) が判断
        # kwarg 名を audit_event にする: structlog の第 1 引数が `event` のため
        # `event=` を渡すと TypeError になり、握ったはずの失敗が例外として表に出る
        _log.warning("access_audit_persist_failed", audit_event=event, error=str(e))
        return False


def _audit_authentication(request: Request, identity: Identity, path: str) -> None:
    """認証成功を記録する (同一 subject は一定間隔に畳む)。"""
    key = identity.subject_hash
    now = time.monotonic()
    last = _last_auth_audit.get(key)
    if last is not None and now - last < _AUTH_AUDIT_INTERVAL_SECONDS:
        return
    _last_auth_audit[key] = now
    _record_audit(request, event="authenticated", subject_hash=key, detail=path[:120])


def _proxy_base_url() -> str:
    """転送先ベース URL。WRITE_RELAY_URL が設定されていれば中継コンテナ経由を使う。"""
    relay = env.flag("WRITE_RELAY_URL", "").strip()
    if relay:
        return relay.rstrip("/")
    return env.flag("FULL_INSTANCE_URL", _DEFAULT_FULL_INSTANCE_URL).rstrip("/")


def _raw_request_path(request: Request, fallback: str) -> str:
    raw_path = request.scope.get("raw_path")
    if isinstance(raw_path, (bytes, bytearray)) and raw_path:
        return raw_path.decode("ascii", errors="strict")
    return fallback


async def _proxy_write(
    request: Request,
    path: str,
    identity: Identity,
    *,
    label: str,
    timeout: float = _PROXY_TIMEOUT_SECONDS,
    body_override: bytes | None = None,
    extra_params: dict[str, str] | None = None,
) -> JSONResponse:
    """認証済みの write / 状態取得を write-relay (または full) へ転送する。

    ⭐ **write の実行主体は常に full**。readonly 自身に書かせると 3 つ壊れる:
    (a) scheduler が居ないので、ジョブ計画の変更が実際の実行に届かない
    (b) config / prompts / .env は :ro マウントなのでファイル書き込みが落ちる
    (c) 「公開しているプロセスが write を持たない」という §12 の構造が崩れる。
    転送なら readonly は口を持つだけで、能力は持たない。
    """
    import httpx

    base = _proxy_base_url()
    body = body_override if body_override is not None else await request.body()
    # 転送してよいヘッダだけを選ぶ。認証情報 (cookie / Cf-Access-*)・Origin・
    # X-Forwarded-*・X-Kuebiko-* は一切渡さない (検証はここで済んでいる)。
    headers = {k: v for k, v in request.headers.items() if k.lower() in ("content-type", "accept")}
    secret = env.flag("INTERNAL_PROXY_SECRET", "").strip()
    if secret:
        headers["X-Internal-Proxy-Secret"] = secret
    params = dict(request.query_params)
    if extra_params:
        params.update(extra_params)
    target_path = _raw_request_path(request, path)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.request(
                request.method,
                f"{base}{target_path}",
                params=params or None,
                content=body or None,
                headers=headers,
            )
        payload: Any = res.json() if res.content else None
    except Exception as e:  # noqa: BLE001 — 到達不可/非 JSON は 502 に畳む
        _log.warning("write_proxy_failed", path=path, label=label, error=str(e))
        return JSONResponse(
            status_code=502,
            content={"detail": "変更の転送に失敗しました (full instance へ到達できません)"},
        )
    _log.info(
        "write_proxied",
        path=path,
        label=label,
        method=request.method,
        status=res.status_code,
        identity=identity.subject_hash,
    )
    return JSONResponse(status_code=res.status_code, content=payload)


async def _proxy_job_run(request: Request, path: str, identity: Identity) -> JSONResponse:
    """認証済みの即時実行を full instance へ転送する (readonly は scheduler 不在)。"""
    return await _proxy_write(request, path, identity, label="job_run")


def build_read_only_middleware(
    verifier: AccessVerifier | None,
) -> Callable[[Request, Callable[[Request], Awaitable[Any]]], Awaitable[Any]]:
    """READ_ONLY=1 用の middleware を組み立てる (verifier=None なら認証層なし)。"""

    async def read_only_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Any]]
    ) -> Any:
        identity: Identity | None = None
        if verifier is not None:
            token = extract_access_token(request.headers, request.cookies)
            if token:
                identity = await verifier.verify(token)
                if identity is None:
                    # 資格情報が提示されたのに検証に失敗した = 監査対象の事象
                    # (トークン無しの匿名アクセスは「拒否」ではないので記録しない —
                    #  公開 URL には bot が来るため証跡が埋もれる)
                    _record_audit(request, event="rejected", detail="invalid_or_expired_token")
        request.state.authenticated = identity is not None
        request.state.auth_available = verifier is not None

        path = request.url.path
        method = request.method

        if method in WRITE_METHODS:
            wclass = classify(method, path)
            if wclass is WriteClass.REMOTE_ALLOWED:
                # 2A (Step B1): 遠隔許可 3 経路すべてを fail-closed (verifier 未設定でも 403)
                if identity is None:
                    return _forbidden("認証が必要です (ログインしてください)", request)
                rule = _rate_limit_rule(path)
                if rule is not None:
                    bucket, limit = rule
                    subject_key = identity.subject_hash or _client_meta(request)[0] or "unknown"
                    allowed, retry_after = _tier1_rate_limiter.check(bucket, subject_key, limit)
                    if not allowed:
                        return JSONResponse(
                            status_code=429,
                            content={
                                "detail": "リクエストが多すぎます。時間をおいて再試行してください",
                                "retry_after": retry_after,
                            },
                            headers={"Retry-After": str(retry_after)},
                        )
                # L3: Tier1 write は監査証跡の DB 書込に失敗したら拒否する (閲覧とは区別)
                audit_ok = _record_audit(
                    request,
                    event="tier1_write",
                    subject_hash=identity.subject_hash,
                    detail=path,
                )
                if audit_ok is False:
                    return JSONResponse(
                        status_code=503,
                        content={"detail": "監査証跡の記録に失敗したため操作を拒否しました"},
                    )
                if is_job_trigger_path(path):
                    return await _proxy_job_run(request, path, identity)
                if path in _POST_ALLOWLIST:
                    clean_body = sanitize_chat_payload(await request.body())
                    return await _proxy_write(
                        request,
                        path,
                        identity,
                        label="assistant_chat",
                        timeout=_CHAT_PROXY_TIMEOUT_SECONDS,
                        body_override=clean_body,
                    )
                if is_translate_post_path(path):
                    return await _proxy_write(
                        request,
                        path,
                        identity,
                        label="article_translate",
                        timeout=_TRANSLATE_PROXY_TIMEOUT_SECONDS,
                        extra_params={"async_mode": "1"},
                    )
                return await call_next(request)
            if identity is not None:
                _record_audit(
                    request,
                    event="rejected",
                    subject_hash=identity.subject_hash,
                    detail=f"write_blocked:{method} {path}",
                )
            return _forbidden("read-only instance: write operations are blocked", request)

        if method in ("GET", "HEAD") and is_read_only_blocked_get(path):
            if identity is not None:
                # Tier1 の到達 (運用ページの閲覧) を記録する
                _audit_authentication(request, identity, path)
                if method == "GET" and is_translate_status_path(path):
                    return await _proxy_write(
                        request,
                        path,
                        identity,
                        label="article_translate_status",
                        timeout=_STATUS_PROXY_TIMEOUT_SECONDS,
                    )
                return await call_next(request)
            return _forbidden("read-only instance: this endpoint is not exposed", request)

        return await call_next(request)

    return read_only_middleware
