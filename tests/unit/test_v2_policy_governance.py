"""WF-3-00b2: DB v2 ポリシー読込・auto-seed・API・M3 policy_drift 監視の単体テスト。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.ops.finding_runner import MONITORS
from src.ops.monitors.policy_drift import check_policy_drift
from src.prompts.envelope import get_envelope_spec
from src.prompts.v2_policy import (
    DB_ENVELOPE_SPECS,
    compute_policy_sha,
    load_v2_policy,
    register_db_envelope_specs,
    save_v2_policy,
)
from src.storage import config_store
from src.storage.config_schema_v2 import (
    TRIAGE_GEO_RESCUE_CONFIG_KEY,
    PolicyDocumentV2,
)
from src.storage.run_history import RunHistoryRepository
from src.tools.release_manifest import ReleaseManifest, release_manifest_scope
from src.ui.api.prompt_blocks import prompt_blocks_api


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "cfg.db"

    def _open(_db_path: Path | None = None) -> sqlite3.Connection:
        del _db_path
        con = sqlite3.connect(str(db))
        con.row_factory = sqlite3.Row
        con.executescript(config_store._DDL)
        con.commit()
        return con

    monkeypatch.setattr(config_store, "_open", _open)
    return db


def test_db_envelope_specs_registered_and_cover_verbatim_and_five_slot() -> None:
    register_db_envelope_specs()
    assert len(DB_ENVELOPE_SPECS) == 14
    for pid in (
        "triage_geo_rescue",
        "ioc_llm_verifier",
        "deep_dive_rubric",
        "pir_spotlight",
        "detect_new",
        "nominate",
    ):
        spec = get_envelope_spec(pid)
        assert spec is not None
        assert spec.layout == "verbatim"
        assert spec.policy_config_key is not None
    ioc = get_envelope_spec("ioc_llm_verifier")
    assert ioc is not None
    assert ioc.policy_config_key == "ioc_llm_verifier_rubric"
    tgr = get_envelope_spec("triage_geo_rescue")
    assert tgr is not None
    assert tgr.policy_config_key == TRIAGE_GEO_RESCUE_CONFIG_KEY


def test_triage_geo_rescue_auto_seeds_from_v1_triage_rubric(isolated_db: Path) -> None:
    del isolated_db
    config_store.save_config(
        "triage_rubric",
        {"sections": [{"body": "ルールA"}, {"body": "ルールB"}]},
        schema_version=1,
    )
    doc = load_v2_policy("triage_geo_rescue")
    assert isinstance(doc, PolicyDocumentV2)
    assert doc.prompt_id == "triage_geo_rescue"
    assert "ルールA" in doc.policy_text
    assert "ルールB" in doc.policy_text
    # v1 triage_rubric must remain untouched
    v1 = config_store.get_config("triage_rubric", schema_version=1)
    assert isinstance(v1, dict) and len(v1["sections"]) == 2


def test_save_v2_policy_validates_five_slot_tokens_and_allows_json_examples(
    isolated_db: Path,
) -> None:
    del isolated_db
    ver = save_v2_policy("triage", '出力例: {"importance": "high"}', note="ok json")
    assert ver == 1
    doc = load_v2_policy("triage")
    assert isinstance(doc, PolicyDocumentV2)
    assert '{"importance": "high"}' in doc.policy_text

    # Jinja token rejected for five_slot v2
    with pytest.raises(ValueError, match="禁止トークン"):
        save_v2_policy("triage", "forbidden {{ title }}")

    # verbatim DB key allows Jinja/placeholder tokens
    ver_verb = save_v2_policy("detect_new", "keep {{ items }} verbatim")
    assert ver_verb == 1


def test_policy_v2_api_get_and_put(isolated_db: Path) -> None:
    del isolated_db
    app = FastAPI()
    app.include_router(prompt_blocks_api)
    client = TestClient(app)

    r0 = client.get("/api/v1/prompts/triage/policy-v2")
    assert r0.status_code == 200
    assert r0.json()["policy"] is None

    r1 = client.put(
        "/api/v1/prompts/triage/policy-v2",
        json={"policy_text": "新しい 5-Slot ポリシー", "note": "v2 test"},
    )
    assert r1.status_code == 200
    assert r1.json()["saved"] is True
    assert r1.json()["schema_version"] == 2

    r2 = client.get("/api/v1/prompts/triage/policy-v2")
    assert r2.status_code == 200
    body = r2.json()
    assert body["policy"]["policy_text"] == "新しい 5-Slot ポリシー"
    assert body["sha"] == compute_policy_sha(body["policy"])

    # Invalid Jinja token -> 400
    r3 = client.put(
        "/api/v1/prompts/triage/policy-v2",
        json={"policy_text": "bad {% if x %}"},
    )
    assert r3.status_code == 400


def test_policy_drift_monitor_v1_quiet_and_v2_detects_mismatch_and_missing(
    isolated_db: Path, tmp_path: Path
) -> None:
    del isolated_db
    assert any(m.name == "policy_drift" for m in MONITORS)
    repo = RunHistoryRepository(db_path=tmp_path / "runs.db")
    now = datetime(2026, 12, 30, 5, 0, tzinfo=UTC)

    # v1 manifest (empty trained_policy_shas) -> 0 findings
    with release_manifest_scope(ReleaseManifest(release_id="v1", policy_schema_version=1)):
        assert check_policy_drift(repo, now) == []

    # Save v2 policy for triage and match its SHA
    save_v2_policy("triage", "trained policy v2")
    live: Any = config_store.get_config("triage_rubric", schema_version=2)
    sha = compute_policy_sha(live)

    m_match = ReleaseManifest(
        release_id="v2",
        policy_schema_version=2,
        trained_policy_shas={"triage": sha},
    )
    with release_manifest_scope(m_match):
        assert check_policy_drift(repo, now) == []

    # Modify policy -> drift finding emitted
    save_v2_policy("triage", "edited after training")
    with release_manifest_scope(m_match):
        findings = check_policy_drift(repo, now)
        assert findings is not None
        assert len(findings) == 1
        assert findings[0].key == "prompt.policy_drift:triage"
        assert findings[0].severity == "warn"

    # Missing v2 row -> drift finding emitted
    m_missing = ReleaseManifest(
        release_id="v2",
        policy_schema_version=2,
        trained_policy_shas={"ground_ach": "deadbeef12345678"},
    )
    with release_manifest_scope(m_missing):
        findings = check_policy_drift(repo, now)
        assert findings is not None
        assert len(findings) == 1
        assert findings[0].key == "prompt.policy_drift:ground_ach"
        assert findings[0].detail["actual_sha"] == ""
