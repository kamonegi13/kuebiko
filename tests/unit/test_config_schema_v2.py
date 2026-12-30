"""WF-3-00b1: app_config_versions schema_version=1/2 coexistence & R-2 strict scoping tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException

from src.storage import config_store
from src.storage.config_schema_v2 import (
    ENVELOPE_PROMPT_CONFIG_KEYS,
    TRIAGE_GEO_RESCUE_CONFIG_KEY,
    validate_v2_policy_text,
)
from src.tools.release_manifest import ReleaseManifest, release_manifest_scope
from src.ui.api import config_history


def test_v2_manifest_reads_v2_prompts_but_keeps_non_prompt_keys_at_v1(tmp_path: Path) -> None:
    db = tmp_path / "cfg.db"
    # Save non-prompt configs at v1 and prompt configs at both v1 and v2
    config_store.save_config("model_tiers", {"fast": "old-s"}, schema_version=1, db_path=db)
    config_store.save_config("feeds", [{"url": "https://a.invalid"}], schema_version=1, db_path=db)
    config_store.save_config(
        "triage_rubric", {"policy_text": "v1 triage"}, schema_version=1, db_path=db
    )
    config_store.save_config(
        "triage_rubric", {"policy_text": "v2 triage"}, schema_version=2, db_path=db
    )
    config_store.save_config(
        TRIAGE_GEO_RESCUE_CONFIG_KEY, {"policy_text": "v1 geo"}, schema_version=1, db_path=db
    )
    config_store.save_config(
        TRIAGE_GEO_RESCUE_CONFIG_KEY, {"policy_text": "v2 geo"}, schema_version=2, db_path=db
    )

    # Under v1 manifest (default): reads v1 everywhere
    assert config_store.get_config("triage_rubric", db_path=db) == {"policy_text": "v1 triage"}
    assert config_store.get_config("model_tiers", db_path=db) == {"fast": "old-s"}

    # Under v2 manifest (R-2): prompt keys resolve to v2, non-prompt keys stay strictly v1!
    v2 = ReleaseManifest(release_id="s28", policy_schema_version=2)
    with release_manifest_scope(v2):
        assert config_store.get_config("triage_rubric", db_path=db) == {"policy_text": "v2 triage"}
        assert config_store.get_config(TRIAGE_GEO_RESCUE_CONFIG_KEY, db_path=db) == {
            "policy_text": "v2 geo"
        }
        assert config_store.get_config("model_tiers", db_path=db) == {"fast": "old-s"}
        assert config_store.get_config("feeds", db_path=db) == [{"url": "https://a.invalid"}]
        assert "model_tiers" not in ENVELOPE_PROMPT_CONFIG_KEYS
        assert "release_manifest" not in ENVELOPE_PROMPT_CONFIG_KEYS


def test_v2_variable_guard_scope_and_json_examples_allowed() -> None:
    # v1 five_slot key with {candidates} is allowed
    validate_v2_policy_text("judgment_rubric", {"text": "候補: {candidates}"}, schema_version=1)
    # v2 verbatim key with {{ var }} is allowed
    validate_v2_policy_text("detect_new_rubric", {"policy_text": "{{ title }}"}, schema_version=2)
    # v2 five_slot key with JSON example {...} is allowed!
    validate_v2_policy_text(
        "triage_rubric",
        {"policy_text": 'JSON: {"decision": "keep", "reason": "high"}'},
        schema_version=2,
    )
    # v2 five_slot key with forbidden placeholders or Jinja control is rejected
    with pytest.raises(ValueError, match="禁止トークン"):
        validate_v2_policy_text(
            "judgment_rubric", {"policy_text": "候補: {candidates}"}, schema_version=2
        )
    with pytest.raises(ValueError, match="禁止トークン"):
        validate_v2_policy_text(
            "triage_rubric", {"policy_text": "{% if x %}bad{% endif %}"}, schema_version=2
        )


def test_config_history_cross_schema_revert_raises_400(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import MagicMock

    db = tmp_path / "hist2.db"
    orig_get = config_store.get_config_version_with_schema
    orig_save = config_store.save_config
    v1 = orig_save("triage_rubric", {"policy_text": "v1"}, schema_version=1, db_path=db)
    v2 = orig_save("triage_rubric", {"policy_text": "v2"}, schema_version=2, db_path=db)
    monkeypatch.setattr(
        config_store,
        "get_config_version_with_schema",
        lambda k, ver, db_path=None: orig_get(k, ver, db_path=db),
    )
    monkeypatch.setattr(
        config_store,
        "save_config",
        lambda k, val, note="", schema_version=1, db_path=None: orig_save(
            k, val, note=note, schema_version=schema_version, db_path=db
        ),
    )
    req = MagicMock()
    # Current manifest is v1, trying to revert to v2 row -> 400!
    with pytest.raises(HTTPException) as exc_info:
        config_history.revert_config(req, "triage_rubric", config_history.RevertRequest(version=v2))
    assert exc_info.value.status_code == 400

    # Same-schema revert (v1 -> v1) succeeds!
    res = config_history.revert_config(
        req, "triage_rubric", config_history.RevertRequest(version=v1)
    )
    assert res["reverted"] is True
