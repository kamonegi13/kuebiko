"""Step B2a: write-relay 狭域中継・chat payload 除去・非同期翻訳 202 + status ポーリングテスト。"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.ui.api import article_ops
from src.ui.write_relay import create_relay_app, resolve_relay_route, sanitize_chat_payload


class TestWriteRelayRoutingAndSanitization:
    def test_allows_only_four_whitelisted_routes(self) -> None:
        assert resolve_relay_route("POST", "/api/v1/jobs/hourly-collect/run") is not None
        assert resolve_relay_route("POST", "/api/v1/assistant/chat") is not None
        assert (
            resolve_relay_route("POST", "/api/v1/articles/https://x.test/a/translate") is not None
        )
        assert (
            resolve_relay_route("GET", "/api/v1/articles/https://x.test/a/translate/status")
            is not None
        )
        # 他の管理系 write / read はすべて拒否
        assert resolve_relay_route("POST", "/api/v1/model-tiers") is None
        assert resolve_relay_route("POST", "/api/v1/channels") is None
        assert resolve_relay_route("GET", "/api/v1/jobs") is None
        assert resolve_relay_route("POST", "/api/v1/jobs/../model-tiers/run") is None
        assert resolve_relay_route("DELETE", "/api/v1/assistant/chat") is None

    def test_sanitize_chat_payload_strips_model_override(self) -> None:
        raw = json.dumps(
            {
                "message": "最近の動向は？",
                "history": [{"role": "user", "content": "hi"}],
                "model": "anthropic:claude-opus-4-7",
                "extra_evil": True,
            }
        ).encode("utf-8")
        cleaned = json.loads(sanitize_chat_payload(raw))
        assert cleaned == {
            "message": "最近の動向は？",
            "history": [{"role": "user", "content": "hi"}],
        }
        assert "model" not in cleaned

    def test_relay_enforces_secret_and_forwards_whitelisted_only(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("INTERNAL_PROXY_SECRET", "s3cr3t-token")
        monkeypatch.setenv("FULL_INSTANCE_URL", "http://kuebiko:8000")

        forwarded: list[dict[str, Any]] = []

        class _FakeResp:
            status_code = 200
            content = b'{"answer":"ok"}'

            def json(self) -> dict[str, Any]:
                return {"answer": "ok"}

        class _FakeClient:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                self.timeout = kwargs.get("timeout")

            async def __aenter__(self) -> _FakeClient:
                return self

            async def __aexit__(self, *args: Any) -> bool:
                return False

            async def request(self, method: str, url: str, **kwargs: Any) -> _FakeResp:
                forwarded.append({"method": method, "url": url, "timeout": self.timeout, **kwargs})
                return _FakeResp()

        monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
        client = TestClient(create_relay_app())

        assert client.get("/health").status_code == 200
        # 未許可ルートは 403
        assert (
            client.post(
                "/api/v1/model-tiers",
                json={"tiers": {}},
                headers={"X-Internal-Proxy-Secret": "s3cr3t-token"},
            ).status_code
            == 403
        )
        # シークレット不一致は 403
        assert (
            client.post(
                "/api/v1/assistant/chat",
                json={"message": "hi"},
                headers={"X-Internal-Proxy-Secret": "wrong"},
            ).status_code
            == 403
        )
        # 正規リクエスト: model は除去され、Origin / Cookie / X-Internal-* は転送されない
        res = client.post(
            "/api/v1/assistant/chat",
            json={"message": "hello", "model": "anthropic:claude-opus-4-7"},
            headers={
                "X-Internal-Proxy-Secret": "s3cr3t-token",
                "Origin": "https://evil.example",
                "X-Forwarded-For": "1.2.3.4",
                "X-Kuebiko-Spoof": "1",
            },
        )
        assert res.status_code == 200
        assert len(forwarded) == 1
        req = forwarded[0]
        assert req["url"] == "http://kuebiko:8000/api/v1/assistant/chat"
        assert req["timeout"] == 120.0
        assert json.loads(req["content"]) == {"message": "hello"}
        hdr_keys = {k.lower() for k in req["headers"]}
        assert "origin" not in hdr_keys
        assert "x-internal-proxy-secret" not in hdr_keys
        assert "x-forwarded-for" not in hdr_keys
        assert "x-kuebiko-spoof" not in hdr_keys


class TestAsyncArticleTranslate:
    def test_async_mode_returns_202_dedups_and_completes_via_status(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        article_ops.reset_translate_jobs()

        class _FakeRepo:
            def __init__(self) -> None:
                self.body_ja: str | None = None

            def get_article(self, aid: str) -> dict[str, str] | None:
                return {"article_id": aid} if aid == "a1" else None

            def get_article_body_ja(self, aid: str) -> str | None:
                return self.body_ja

            def get_article_body(self, aid: str) -> str:
                return "This is an English threat intelligence report about APT activity."

            def update_article_body_ja(self, aid: str, text: str) -> None:
                self.body_ja = text

            def clear_body_ja_chunks(self, aid: str) -> None:
                pass

        class _Progress:
            text = "これはAPT活動に関する日本語訳です。"
            partial_text = ""
            done_chunks = 1
            total_chunks = 1

        async def _fake_translate(*args: Any, **kwargs: Any) -> _Progress:
            await asyncio.sleep(0.01)
            return _Progress()

        monkeypatch.setattr(article_ops, "build_llm_for", lambda *a, **kw: object())
        monkeypatch.setattr(article_ops, "load_app_config", lambda: object())
        monkeypatch.setattr(article_ops, "translate_body_resumable", _fake_translate)

        app = FastAPI()
        app.state.repo = _FakeRepo()
        app.include_router(article_ops.article_ops_api)

        with TestClient(app) as client:
            assert client.get("/api/v1/articles/a1/translate/status").json()["status"] == "idle"
            r1 = client.post("/api/v1/articles/a1/translate?async_mode=1")
            assert r1.status_code == 202
            assert r1.json()["status"] == "running"
            # 実行中の重複 POST も 202 で重複実行しない
            r_dup = client.post("/api/v1/articles/a1/translate?async_mode=1")
            assert r_dup.status_code == 202

            # 完了をポーリングして status で本文取得できる
            import time

            st: dict[str, Any] = {}
            for _ in range(30):
                st = client.get("/api/v1/articles/a1/translate/status").json()
                if st["status"] != "running":
                    break
                time.sleep(0.01)
            assert st["status"] == "done"
            assert st["body_ja"] == "これはAPT活動に関する日本語訳です。"

            # キャッシュ済みなら async_mode=1 でも 200 即返却
            r2 = client.post("/api/v1/articles/a1/translate?async_mode=1")
            assert r2.status_code == 200
            assert r2.json()["cached"] is True
        article_ops.reset_translate_jobs()
