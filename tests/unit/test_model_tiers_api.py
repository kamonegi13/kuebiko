"""model_tiers API の接続先保存テスト (SF-28: 保存済み鍵ありでの host 変更拒否)。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.storage import config_store
from src.storage.db_backend import connect as _real_connect
from src.tools import llm_endpoints
from src.ui.api.model_tiers import model_tiers_api


def _setup_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "test.db"
    monkeypatch.setattr(config_store, "_backend_connect", lambda _p=None: _real_connect(db))
    llm_endpoints.invalidate_llm_endpoints_cache()
    app = FastAPI()
    app.include_router(model_tiers_api)
    return TestClient(app)


def test_changing_endpoint_host_with_stored_key_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_client(tmp_path, monkeypatch)
    initial = [{"name": "openai", "base_url": "https://api.openai.com/v1"}]
    res = client.post("/api/v1/model-tiers/endpoints", json={"endpoints": initial})
    assert res.status_code == 200

    monkeypatch.setattr(
        llm_endpoints,
        "endpoint_api_key",
        lambda name: "sk-stored-secret" if name == "openai" else "",
    )

    # host を変えようとすると 400
    changed_host = [{"name": "openai", "base_url": "https://evil.example.com/v1"}]
    res2 = client.post("/api/v1/model-tiers/endpoints", json={"endpoints": changed_host})
    assert res2.status_code == 400
    assert (
        "接続先「openai」の URL を変えるには、先に API キーを削除してください"
        in res2.json()["detail"]
    )

    # scheme や port の変更も拒否
    changed_port = [{"name": "openai", "base_url": "https://api.openai.com:8443/v1"}]
    res3 = client.post("/api/v1/model-tiers/endpoints", json={"endpoints": changed_port})
    assert res3.status_code == 400

    # キーを削除すれば host 変更は通る
    monkeypatch.setattr(llm_endpoints, "endpoint_api_key", lambda _name: "")
    res4 = client.post("/api/v1/model-tiers/endpoints", json={"endpoints": changed_host})
    assert res4.status_code == 200


def test_same_host_path_change_is_allowed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _setup_client(tmp_path, monkeypatch)
    initial = [{"name": "openai", "base_url": "https://api.openai.com/v1"}]
    assert (
        client.post("/api/v1/model-tiers/endpoints", json={"endpoints": initial}).status_code == 200
    )

    monkeypatch.setattr(
        llm_endpoints,
        "endpoint_api_key",
        lambda name: "sk-stored-secret" if name == "openai" else "",
    )

    # 同一 scheme/host/port のパス変更だけなら許可される
    same_origin = [{"name": "openai", "base_url": "https://api.openai.com/v2/chat"}]
    res = client.post("/api/v1/model-tiers/endpoints", json={"endpoints": same_origin})
    assert res.status_code == 200
    assert res.json()["saved"] is True
