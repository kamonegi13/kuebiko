"""READ_ONLY instance の遮断境界テスト (2026-07-31 / 08-01)。

3 層の境界を固定する:

- Tier0 匿名: 公開 read API と SPA は通る。
- Tier1 認証済み (Cloudflare Access): denylist の運用系 read API と
  ジョブ即時実行 (full instance への proxy) が通る。
- Tier2: それ以外の write は認証の有無に関わらず 403。

サイドバー flash 根治の seed (``window.__READ_ONLY__`` 等) も併せて検証する。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.ui.read_only_policy import (
    is_job_trigger_path,
    is_read_only_allowed_post,
    is_read_only_blocked_get,
)
from src.ui.services.cf_access import AccessConfig, Identity
from tests.unit.test_ui_app import _bootstrap_project

# 検証をすり抜けさせないための stub verifier (実際の JWT 検証は test_cf_access.py)
_VALID_TOKEN = "valid-token"


class _StubVerifier:
    """token == _VALID_TOKEN のときだけ Identity を返す AccessVerifier 相当。"""

    def __init__(self) -> None:
        self.config = AccessConfig(team_domain="team.cloudflareaccess.com", aud="aud")

    async def verify(self, token: str) -> Identity | None:
        if token == _VALID_TOKEN:
            return Identity(subject="sub-1", email="user@example.com")
        return None


# fullOnly ページの read API (公開 instance から遮断すべきもの)
BLOCKED_GET_PATHS = [
    "/api/v1/jobs",
    "/api/v1/jobs/direct-rss-fetch",
    "/api/v1/schedule",
    "/api/v1/prompts",
    "/api/v1/prompts/file",
    "/api/v1/config",
    "/api/v1/config/yaml",
    "/api/v1/config/source-quality",
    "/api/v1/config-history",
    "/api/v1/config-history/routing",
    "/api/v1/match-lists",
    "/api/v1/model-tiers",
    "/api/v1/mobile-tunnel/status",
    "/api/v1/host-watchdog/status",
    "/api/v1/taxonomy-review",
    "/api/v1/editorial-quality",
    "/api/v1/flow",
    "/api/v1/routing-rules",
    "/api/v1/product-routing",
]

# 匿名 (Tier0) が読める API。2026-08-25 に denylist から allowlist へ反転したため、
# **ここに挙げたものだけ**が通る。以前は health-status / history / subscriptions /
# channels / actors も匿名で読めていたが、いずれも運用情報なので Tier1 へ移した。
PUBLIC_GET_PATHS = [
    "/api/health",
    "/api/v1/runtime-flags",
    "/api/v1/vocabularies",
    "/api/v1/public/news",
    "/api/v1/public/news/ev-1",
]

# 反転で匿名から外れたもの (認証すれば従来どおり読める)
NOW_AUTHENTICATED_ONLY = [
    "/api/v1/health-status",
    "/api/v1/history",
    "/api/v1/subscriptions",
    "/api/v1/channels",
    "/api/v1/actors",
    "/api/v1/eventnews",
    "/api/v1/articles",
    "/api/v1/search",
]


class TestBlockedGetJudgement:
    """_is_read_only_blocked_get の純関数テスト。"""

    @pytest.mark.parametrize("path", BLOCKED_GET_PATHS)
    def test_operational_paths_are_blocked(self, path: str) -> None:
        assert is_read_only_blocked_get(path) is True

    @pytest.mark.parametrize("path", PUBLIC_GET_PATHS)
    def test_public_paths_are_not_blocked(self, path: str) -> None:
        assert is_read_only_blocked_get(path) is False

    @pytest.mark.parametrize("path", NOW_AUTHENTICATED_ONLY)
    def test_operational_reads_need_authentication(self, path: str) -> None:
        """default-deny 化 (2026-08-25) で匿名から外れたもの。"""
        assert is_read_only_blocked_get(path) is True

    @pytest.mark.parametrize(
        "path",
        [
            # 境界一致: allowlist の prefix に単なる前方一致で乗らない
            "/api/v1/public/newsfeed",
            "/api/v1/vocabularies-admin",
            "/api/v1/runtime-flags-debug",
        ],
    )
    def test_allowlist_prefix_boundary_does_not_overmatch(self, path: str) -> None:
        assert is_read_only_blocked_get(path) is True

    @pytest.mark.parametrize(
        "path",
        [
            "/",
            "/logout",
            "/app",
            "/app/",
            "/app/news",
            "/app/assets/x.js",
            "/app/pwa/manifest.webmanifest",
            "/auth",
            "/auth/login",
            "/static/style.css",
        ],
    )
    def test_non_api_paths_stay_public(self, path: str) -> None:
        """SPA の shell・assets・認証導線は公開のまま (弾くと画面が出ない)。"""
        assert is_read_only_blocked_get(path) is False

    @pytest.mark.parametrize(
        "path",
        [
            # 旧 HTMX 時代の経路 (2026-12-09: /runs/{id}/log が匿名で 237KB 読めていた)
            "/runs",
            "/runs/11580",
            "/runs/11580/log",
            "/runs/11580/status",
            "/runs/11580/stream",
            "/config",
            "/prompts",
            "/subscriptions",
            "/history",
            "/schedule",
            "/intel-graph",
            "/intel-graph/actors",
            "/health",
            # 境界一致: allowlist の prefix に単なる前方一致で乗らない
            "/application",
            "/authx",
            "/staticfiles",
            "/appendix/runs",
            # 未知の非 API 経路は既定で遮断 (default-deny)
            "/anything-new",
        ],
    )
    def test_legacy_and_unknown_non_api_paths_are_blocked(self, path: str) -> None:
        """/api/ 以外も default-deny。公開してよい入口 (SPA・認証・静的) だけを許す。"""
        assert is_read_only_blocked_get(path) is True


class TestAllowedPostJudgement:
    """_is_read_only_allowed_post の純関数テスト (既存挙動の固定)。"""

    def test_assistant_chat_is_allowed(self) -> None:
        assert is_read_only_allowed_post("/api/v1/assistant/chat") is True

    def test_article_translate_is_allowed(self) -> None:
        assert is_read_only_allowed_post("/api/v1/articles/abc/123/translate") is True

    def test_other_posts_are_not_allowed(self) -> None:
        assert is_read_only_allowed_post("/api/v1/channels") is False
        assert is_read_only_allowed_post("/api/v1/taxonomy-review/x/approve") is False


def _write_spa_stub(project: Path) -> None:
    """react_spa_fallback を有効化する frontend/dist の最小 stub。"""
    dist = project / "frontend" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        "<!doctype html><html><head><title>kuebiko</title></head>"
        "<body><div id='root'></div></body></html>",
        encoding="utf-8",
    )


@pytest.fixture
def read_only_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    project = _bootstrap_project(tmp_path)
    _write_spa_stub(project)
    monkeypatch.setenv("CTI_PROJECT_ROOT", str(project))
    monkeypatch.chdir(project)

    # READ_ONLY_FLAG は import 時に env から確定するため、直接 monkeypatch する。
    # env も併せて立てる (runtime-flags endpoint は env を直接読む)
    # ⚠ READ_ONLY_FLAG は src.ui.app の **import 時** に env から確定する定数。
    # READ_ONLY=1 を立てた状態で初回 import するとセッション全体に漏れ、後続の
    # 通常テストが全部 403 になる (実測)。**env より先に import** して確定させる。
    from src.ui import app as app_module

    monkeypatch.setenv("READ_ONLY", "1")
    monkeypatch.setattr(app_module, "READ_ONLY_FLAG", True)
    fresh_app = app_module.create_app()
    with TestClient(fresh_app) as c:
        yield c


class TestReadOnlyMiddleware:
    """middleware 統合: 実 app に対する 403 / 素通しの境界。"""

    @pytest.mark.parametrize("path", ["/api/v1/jobs", "/api/v1/config", "/api/v1/prompts/file"])
    def test_blocked_get_returns_403(self, read_only_client: TestClient, path: str) -> None:
        res = read_only_client.get(path)
        assert res.status_code == 403
        assert res.json()["detail"] == "read-only instance: this endpoint is not exposed"

    def test_blocked_head_returns_403(self, read_only_client: TestClient) -> None:
        assert read_only_client.head("/api/v1/jobs").status_code == 403

    @pytest.mark.parametrize(
        "path",
        ["/runs/1/log", "/runs/1/status", "/runs/1/stream", "/runs", "/history", "/config"],
    )
    def test_legacy_non_api_routes_return_403(
        self, read_only_client: TestClient, path: str
    ) -> None:
        """旧 HTMX 経路は匿名で読めない (run ログの露出、2026-12-09)。"""
        res = read_only_client.get(path, follow_redirects=False)
        assert res.status_code == 403

    @pytest.mark.parametrize(
        "path",
        [
            "//runs/1/log",
            "/%72uns/1/log",  # %72 = 'r'
            "/runs/1/log/",
            "/runs;x/1/log",
            "/./runs/1/log",
            "/static/../runs/1/log",
        ],
    )
    def test_path_variants_do_not_reach_runs(self, read_only_client: TestClient, path: str) -> None:
        """正規化の差で旧経路に届かない (判定とルーティングは同じ scope path を見る)。"""
        res = read_only_client.get(path, follow_redirects=False)
        assert res.status_code in (403, 404)
        assert "pipeline" not in res.text[:200]

    def test_head_on_legacy_route_returns_403(self, read_only_client: TestClient) -> None:
        assert read_only_client.head("/runs/1/log").status_code == 403

    @pytest.mark.parametrize("method", ["post", "put", "delete"])
    def test_write_on_legacy_route_returns_403(
        self, read_only_client: TestClient, method: str
    ) -> None:
        res = getattr(read_only_client, method)("/runs/1/log")
        assert res.status_code == 403

    @pytest.mark.parametrize("path", ["/app", "/app/news", "/auth/login", "/static/style.css"])
    def test_public_entrypoints_are_not_blocked(
        self, read_only_client: TestClient, path: str
    ) -> None:
        """default-deny にしても、SPA・認証導線・静的資産は匿名で届く (公開サイトを壊さない)。"""
        res = read_only_client.get(path, follow_redirects=False)
        assert res.status_code != 403

    def test_public_get_passes_through(self, read_only_client: TestClient) -> None:
        res = read_only_client.get("/api/v1/runtime-flags")
        assert res.status_code == 200
        assert res.json()["read_only"] is True

    def test_channels_now_requires_authentication(self, read_only_client: TestClient) -> None:
        """2026-08-25: 公開面はニュースサイトになり、チャンネル情報は運用情報として Tier1 へ。"""
        assert read_only_client.get("/api/v1/channels").status_code == 403

    def test_write_post_still_blocked(self, read_only_client: TestClient) -> None:
        res = read_only_client.post("/api/v1/channels", json={"channels": []})
        assert res.status_code == 403
        assert "write operations are blocked" in res.json()["detail"]


class TestTriggerPathJudgement:
    """Tier1 の唯一の write (ジョブ即時実行) の path 判定。"""

    def test_run_path_matches(self) -> None:
        assert is_job_trigger_path("/api/v1/jobs/direct-rss-fetch/run") is True
        assert is_job_trigger_path("/api/v1/jobs/morning_brief.v2/run") is True

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v1/jobs/x/schedule",  # 別 write endpoint に化けない
            "/api/v1/jobs//run",
            "/api/v1/jobs/../config/run",  # traversal
            "/api/v1/jobs/x/run/extra",
            "/api/v1/jobs/x%2F..%2Fy/run",
            "/api/v1/jobs",
        ],
    )
    def test_non_run_paths_do_not_match(self, path: str) -> None:
        assert is_job_trigger_path(path) is False


@pytest.fixture
def access_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    """Cloudflare Access 設定済みの readonly instance (検証は stub)。"""
    project = _bootstrap_project(tmp_path)
    _write_spa_stub(project)
    monkeypatch.setenv("CTI_PROJECT_ROOT", str(project))
    monkeypatch.chdir(project)
    # ⚠ READ_ONLY_FLAG は src.ui.app の **import 時** に env から確定する定数。
    # READ_ONLY=1 を立てた状態で初回 import するとセッション全体に漏れ、後続の
    # 通常テストが全部 403 になる (実測)。**env より先に import** して確定させる。
    from src.ui import app as app_module

    monkeypatch.setenv("READ_ONLY", "1")
    monkeypatch.setenv("CF_ACCESS_TEAM_DOMAIN", "team.cloudflareaccess.com")
    monkeypatch.setenv("CF_ACCESS_AUD", "a" * 64)

    monkeypatch.setattr(app_module, "READ_ONLY_FLAG", True)
    monkeypatch.setattr(app_module, "AccessVerifier", lambda _config: _StubVerifier())
    with TestClient(app_module.create_app()) as c:
        yield c


def _auth(token: str = _VALID_TOKEN) -> dict[str, str]:
    return {"Cf-Access-Jwt-Assertion": token}


class TestTier1Access:
    """認証済みだけが到達できる層 (denylist 閲覧 + 即時実行)。"""

    def test_blocked_get_is_allowed_when_authenticated(self, access_client: TestClient) -> None:
        assert access_client.get("/api/v1/jobs", headers=_auth()).status_code == 200

    def test_blocked_get_stays_403_when_anonymous(self, access_client: TestClient) -> None:
        assert access_client.get("/api/v1/jobs").status_code == 403

    def test_legacy_route_is_403_anonymous_but_open_to_authenticated(
        self, access_client: TestClient
    ) -> None:
        """旧経路は匿名では 403。Access 認証済みの運用者 (Tier1) は従来どおり届く。"""
        assert access_client.get("/runs/1/log", follow_redirects=False).status_code == 403
        authed = access_client.get("/runs/1/log", headers=_auth(), follow_redirects=False)
        assert authed.status_code != 403

    def test_blocked_get_stays_403_with_invalid_token(self, access_client: TestClient) -> None:
        res = access_client.get("/api/v1/jobs", headers=_auth("forged"))
        assert res.status_code == 403

    def test_cookie_token_is_accepted(self, access_client: TestClient) -> None:
        access_client.cookies.set("CF_Authorization", _VALID_TOKEN)
        try:
            assert access_client.get("/api/v1/jobs").status_code == 200
        finally:
            access_client.cookies.clear()

    def test_runtime_flags_report_auth_state(self, access_client: TestClient) -> None:
        anon = access_client.get("/api/v1/runtime-flags").json()
        # 公開版のオリジン (2026-10-08) は実行環境の .env しだいなので形だけ見る
        assert isinstance(anon.pop("public_site_origin"), str)
        assert anon == {
            "read_only": True,
            "authenticated": False,
            "auth_available": True,
            # 遠隔 write は既定で閉じている (2026-08-29)。
            "remote_write": False,
        }
        authed = access_client.get("/api/v1/runtime-flags", headers=_auth()).json()
        assert authed["authenticated"] is True

    def test_llm_post_requires_auth_once_access_configured(self, access_client: TestClient) -> None:
        anon = access_client.post("/api/v1/assistant/chat", json={})
        assert anon.status_code == 403
        assert "認証が必要です" in anon.json()["detail"]
        # 認証済みは middleware を通過する (422 = endpoint のスキーマ検証まで到達)
        authed = access_client.post("/api/v1/assistant/chat", json={}, headers=_auth())
        assert authed.status_code != 403

    def test_llm_post_stays_anonymous_when_access_not_configured(
        self, read_only_client: TestClient
    ) -> None:
        # 段階導入: Access 未設定なら従来どおり匿名で使える
        assert read_only_client.post("/api/v1/assistant/chat", json={}).status_code != 403

    def test_tier2_write_stays_blocked_even_when_authenticated(
        self, access_client: TestClient
    ) -> None:
        res = access_client.post("/api/v1/channels", json={"channels": []}, headers=_auth())
        assert res.status_code == 403
        assert "write operations are blocked" in res.json()["detail"]


class TestJobRunProxy:
    """即時実行は full instance へ narrow proxy される (readonly は scheduler 不在)。"""

    @pytest.fixture
    def proxy_calls(self, monkeypatch: pytest.MonkeyPatch) -> list[str]:
        import httpx

        calls: list[str] = []

        class _FakeResponse:
            status_code = 200
            content = b"{}"

            def json(self) -> dict[str, Any]:
                return {"ok": True, "job_id": "direct-rss-fetch"}

        class _FakeClient:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            async def __aenter__(self) -> _FakeClient:
                return self

            async def __aexit__(self, *args: Any) -> bool:
                return False

            async def request(self, method: str, url: str, **kwargs: Any) -> _FakeResponse:
                # 転送は request() 経由 (即時実行も設定変更も同じ口を通る)。
                calls.append(url)
                return _FakeResponse()

        monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
        return calls

    def test_authenticated_run_is_proxied_to_full_instance(
        self, access_client: TestClient, proxy_calls: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FULL_INSTANCE_URL", "http://kuebiko:8000")
        res = access_client.post("/api/v1/jobs/direct-rss-fetch/run", headers=_auth())
        assert res.status_code == 200
        assert res.json()["ok"] is True
        assert proxy_calls == ["http://kuebiko:8000/api/v1/jobs/direct-rss-fetch/run"]

    def test_anonymous_run_is_rejected_without_proxying(
        self, access_client: TestClient, proxy_calls: list[str]
    ) -> None:
        assert access_client.post("/api/v1/jobs/direct-rss-fetch/run").status_code == 403
        assert proxy_calls == []

    def test_proxy_failure_returns_502(
        self, access_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import httpx

        class _BrokenClient:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            async def __aenter__(self) -> _BrokenClient:
                return self

            async def __aexit__(self, *args: Any) -> bool:
                return False

            async def post(self, url: str) -> Any:
                raise RuntimeError("connection refused")

        monkeypatch.setattr(httpx, "AsyncClient", _BrokenClient)
        res = access_client.post("/api/v1/jobs/direct-rss-fetch/run", headers=_auth())
        assert res.status_code == 502


class TestAuthRoutes:
    """ログイン導線 (認証自体は Cloudflare Access が edge で行う)。"""

    def test_login_redirects_to_app(self, access_client: TestClient) -> None:
        res = access_client.get("/auth/login", follow_redirects=False)
        assert res.status_code == 302
        assert res.headers["location"] == "/app/"

    def test_logout_clears_cookie_then_returns_to_app(self, access_client: TestClient) -> None:
        # 素の redirect だと Cloudflare のログアウト画面で行き止まりになるため、
        # 中継ページで cookie を破棄してからアプリへ戻す (2026-08-01)
        res = access_client.get("/logout", follow_redirects=False)
        assert res.status_code == 200
        assert "/cdn-cgi/access/logout" in res.text
        assert "/app/" in res.text  # JS・meta refresh・リンクのいずれでも戻れる
        assert "noscript" in res.text

    def test_logout_is_outside_access_protected_prefix(self, access_client: TestClient) -> None:
        # ログアウトが /auth/ 配下にあると、cookie 破棄後の未認証リクエストが
        # Access のログイン画面へ送られてしまう (実運用で踏んだ罠の回帰テスト)
        assert not access_client.app.url_path_for("logout").startswith("/auth")  # type: ignore[attr-defined]

    def test_legacy_auth_logout_redirects_to_public_logout(self, access_client: TestClient) -> None:
        res = access_client.get("/auth/logout", follow_redirects=False)
        assert res.status_code == 302
        assert res.headers["location"] == "/logout"

    def test_logout_falls_back_to_app_when_unconfigured(self, read_only_client: TestClient) -> None:
        res = read_only_client.get("/logout", follow_redirects=False)
        assert res.status_code == 302
        assert res.headers["location"] == "/app/"


class TestSpaReadOnlySeed:
    """react_spa_fallback の runtime flag 埋め込み (flash 根治)。"""

    def test_read_only_true_is_embedded(self, read_only_client: TestClient) -> None:
        res = read_only_client.get("/app/daily-brief")
        assert res.status_code == 200
        assert "window.__READ_ONLY__=true" in res.text
        assert "window.__AUTH_AVAILABLE__=false" in res.text
        assert "window.__PUBLIC_SITE_ORIGIN__=" in res.text
        assert res.headers["cache-control"] == "no-cache"

    def test_auth_state_is_embedded(self, access_client: TestClient) -> None:
        anon = access_client.get("/app/")
        assert "window.__AUTHENTICATED__=false" in anon.text
        assert "window.__AUTH_AVAILABLE__=true" in anon.text
        authed = access_client.get("/app/", headers=_auth())
        assert "window.__AUTHENTICATED__=true" in authed.text

    def test_full_instance_embeds_false(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        project = _bootstrap_project(tmp_path)
        _write_spa_stub(project)
        monkeypatch.setenv("CTI_PROJECT_ROOT", str(project))
        monkeypatch.chdir(project)

        from src.ui import app as app_module

        monkeypatch.setattr(app_module, "READ_ONLY_FLAG", False)
        with TestClient(app_module.create_app()) as c:
            res = c.get("/app")
            assert res.status_code == 200
            assert "window.__READ_ONLY__=false" in res.text


class TestRemoteWriteSwitch:
    """遠隔 write の開閉 (既定 off)。将来「遠隔でもローカル同等に触りたい」場面が
    来たときに env 1 つで開けられるようにしてある。"""

    def test_default_is_closed(self) -> None:
        # 既定は閉じている。開いていないことを明示的に固定する
        import os

        from src.ui.read_only_policy import _remote_write_enabled

        os.environ.pop("READ_ONLY_ALLOW_REMOTE_WRITE", None)
        assert _remote_write_enabled() is False

    def test_switch_opens_only_on_exact_value(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from src.ui.read_only_policy import _remote_write_enabled

        for value, expected in (("1", True), ("0", False), ("true", False), ("", False)):
            monkeypatch.setenv("READ_ONLY_ALLOW_REMOTE_WRITE", value)
            assert _remote_write_enabled() is expected, value

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v1/model-tiers/anthropic-key",
            "/api/v1/model-tiers/claudecode-token",
            "/api/v1/model-tiers/endpoint-key",
        ],
    )
    def test_credential_paths_are_never_remote(self, path: str) -> None:
        # ⚠ flag を開けても資格情報だけは遮断する。Access のセッションが 1 つ
        #    破られたときの被害が「読まれる」から「鍵を差し替えられる」に変わる。
        from src.ui.read_only_policy import is_credential_write

        assert is_credential_write(path) is True

    def test_ordinary_write_is_not_treated_as_credential(self) -> None:
        from src.ui.read_only_policy import is_credential_write

        assert is_credential_write("/api/v1/notes/abc") is False

    def test_switch_closed_still_blocks_write(self, read_only_client: TestClient) -> None:
        res = read_only_client.post("/api/v1/config", json={})
        assert res.status_code == 403
        assert res.json()["detail"] == "read-only instance: write operations are blocked"


class TestRemoteWrite:
    """遠隔 (Tier1) からの設定変更 (READ_ONLY_ALLOW_REMOTE_WRITE=1)。

    ⚠ 述語 (is_remote_writable) の単体テストとは別に、**middleware を通した結果**を
       見る。関門を入れたら「通した結果」を実際に測る (2026-08-22 の教訓)。
    """

    @pytest.fixture
    def proxied(self, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
        import httpx

        calls: list[tuple[str, str]] = []

        class _Res:
            status_code = 200
            content = b"{}"

            def json(self) -> dict[str, Any]:
                return {"ok": True}

        class _Client:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            async def __aenter__(self) -> _Client:
                return self

            async def __aexit__(self, *args: Any) -> bool:
                return False

            async def request(self, method: str, url: str, **kwargs: Any) -> _Res:
                calls.append((method, url))
                return _Res()

        monkeypatch.setattr(httpx, "AsyncClient", _Client)
        monkeypatch.setenv("READ_ONLY_ALLOW_REMOTE_WRITE", "1")
        monkeypatch.setenv("FULL_INSTANCE_URL", "http://kuebiko:8000")
        return calls

    def test_db_backed_write_is_proxied_to_full(
        self, access_client: TestClient, proxied: list[tuple[str, str]]
    ) -> None:
        res = access_client.post("/api/v1/match-lists", json={"x": 1}, headers=_auth())
        assert res.status_code == 200
        # ⚠ 実行主体は常に full。readonly 自身で処理してはいけない
        #    (scheduler が無く config は :ro なので、書けたつもりで落ちる)。
        assert proxied == [("POST", "http://kuebiko:8000/api/v1/match-lists")]

    def test_file_backed_write_is_not_proxied(
        self, access_client: TestClient, proxied: list[tuple[str, str]]
    ) -> None:
        res = access_client.post("/api/v1/config/env", json={"x": 1}, headers=_auth())
        assert res.status_code == 403
        assert proxied == []

    def test_credential_write_blocked_regardless_of_flag(
        self, access_client: TestClient, proxied: list[tuple[str, str]]
    ) -> None:
        for path in (
            "/api/v1/model-tiers/anthropic-key",
            "/api/v1/channels/alert/webhook",
        ):
            assert access_client.post(path, json={}, headers=_auth()).status_code == 403
        assert proxied == []

    def test_anonymous_write_rejected_even_when_open(
        self, access_client: TestClient, proxied: list[tuple[str, str]]
    ) -> None:
        assert access_client.post("/api/v1/match-lists", json={"x": 1}).status_code == 403
        assert proxied == []

    def test_db_backed_write_rejected_when_flag_closed(
        self, access_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """既定 (0) では従来どおり全 write が 403。開放は明示的な操作でのみ起きる。"""
        monkeypatch.setenv("READ_ONLY_ALLOW_REMOTE_WRITE", "0")
        assert (
            access_client.post("/api/v1/match-lists", json={"x": 1}, headers=_auth()).status_code
            == 403
        )


def test_model_tiers_get_is_not_public() -> None:
    """GET /api/v1/model-tiers (処理ごとの解決済みモデル含む) は匿名公開しない。"""
    from src.ui.read_only_policy import is_public_get

    assert not is_public_get("/api/v1/model-tiers")


def test_health_findings_get_is_not_public() -> None:
    """GET /api/v1/health-findings は匿名公開しない (M3)。"""
    from src.ui.read_only_policy import is_public_get

    assert not is_public_get("/api/v1/health-findings")
    assert is_read_only_blocked_get("/api/v1/health-findings") is True


def test_health_findings_writes_are_local_only(
    access_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/v1/health-findings/{ack,resolve} は遠隔 write 開放時でも 403 (M3)。"""
    monkeypatch.setenv("READ_ONLY_ALLOW_REMOTE_WRITE", "1")
    monkeypatch.setenv("FULL_INSTANCE_URL", "http://kuebiko:8000")
    for path, payload in (
        ("/api/v1/health-findings/ack", {"key": "jobs.failed:x", "days": 7, "note": ""}),
        ("/api/v1/health-findings/resolve", {"key": "jobs.failed:x"}),
    ):
        res = access_client.post(path, json=payload, headers=_auth())
        assert res.status_code == 403
