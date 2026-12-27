"""書き込み経路分類表 (src/ui/write_policy.py) の単体テスト (M6 移行5)。"""

from __future__ import annotations

from src.ui.app import create_app
from src.ui.write_policy import WRITE_ROUTES, WriteClass, classify

_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def test_every_write_route_is_classified() -> None:
    """create_app() の全 write 経路と WRITE_ROUTES のキー集合が完全に一致する。"""
    app = create_app()
    actual: set[tuple[str, str]] = set()
    for route in app.routes:
        methods = getattr(route, "methods", None) or set()
        path = getattr(route, "path", "")
        for method in methods & _WRITE_METHODS:
            actual.add((method, path))

    expected = set(WRITE_ROUTES.keys())
    missing = sorted(actual - expected)
    extra = sorted(expected - actual)
    assert missing == [], f"WRITE_ROUTES に未登録の write 経路: {missing}"
    assert extra == [], f"アプリに存在しない WRITE_ROUTES の余剰経路: {extra}"


def test_remote_allowed_is_exactly_three() -> None:
    """遠隔許可 (remote_allowed) は即時実行・分析チャット・翻訳の 3 本に固定。"""
    remote = {k for k, v in WRITE_ROUTES.items() if v is WriteClass.REMOTE_ALLOWED}
    assert remote == {
        ("POST", "/api/v1/articles/{article_id:path}/translate"),
        ("POST", "/api/v1/assistant/chat"),
        ("POST", "/api/v1/jobs/{job_id}/run"),
    }


def test_classify_matches_templates_and_defaults_to_local_only() -> None:
    assert classify("POST", "/api/v1/assistant/chat") is WriteClass.REMOTE_ALLOWED
    assert classify("POST", "/api/v1/jobs/hourly-collect/run") is WriteClass.REMOTE_ALLOWED
    assert (
        classify("POST", "/api/v1/articles/https://example.com/a/b/translate")
        is WriteClass.REMOTE_ALLOWED
    )
    assert classify("POST", "/api/v1/channels/alert/webhook") is WriteClass.CREDENTIAL
    assert classify("POST", "/api/v1/model-tiers/anthropic-key") is WriteClass.CREDENTIAL
    assert classify("POST", "/api/v1/health-findings/ack") is WriteClass.LOCAL_ONLY
    assert classify("PUT", "/api/v1/notes/https://example.com/a/b") is WriteClass.LOCAL_ONLY
    assert classify("POST", "/api/v1/unknown/new-endpoint") is WriteClass.LOCAL_ONLY


def test_read_only_helpers_agree_with_classify() -> None:
    """is_read_only_allowed_post / is_job_trigger_path が classify と一致する。"""
    from src.ui.read_only_policy import is_job_trigger_path, is_read_only_allowed_post

    for path in (
        "/api/v1/assistant/chat",
        "/api/v1/articles/https://example.com/a/translate",
    ):
        assert is_read_only_allowed_post(path) is True
        assert classify("POST", path) is WriteClass.REMOTE_ALLOWED
    assert is_job_trigger_path("/api/v1/jobs/hourly-collect/run") is True
    assert classify("POST", "/api/v1/jobs/hourly-collect/run") is WriteClass.REMOTE_ALLOWED
    assert is_read_only_allowed_post("/api/v1/match-lists") is False
    assert is_job_trigger_path("/api/v1/match-lists") is False
