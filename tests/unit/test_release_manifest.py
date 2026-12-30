"""WF-3-00c: release_manifest schema, ContextVar pinning, precedence, and path resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.tools.release_manifest import (
    DEFAULT_V1_MANIFEST,
    ReleaseManifest,
    active_release_manifest,
    invalidate_release_manifest_cache,
    release_manifest_scope,
    resolve_ml_artifact_path,
    resolve_model_tier_override,
    resolve_policy_schema_version,
    resolve_probe_thresholds_path,
    resolve_release_flag,
)


def test_default_manifest_is_v1_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RELEASE_MANIFEST_FORCE_V1", raising=False)
    invalidate_release_manifest_cache()
    m = active_release_manifest()
    assert m == DEFAULT_V1_MANIFEST
    assert m.release_id == "v1"
    assert resolve_policy_schema_version() == 1


def test_scope_pins_v2_manifest_and_overrides_flags_and_tiers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("RELEASE_MANIFEST_FORCE_V1", raising=False)
    rel_dir = tmp_path / "r28"
    rel_dir.mkdir()
    ml_file = rel_dir / "triage_model.json"
    ml_file.write_text("{}", encoding="utf-8")
    probe_file = rel_dir / "probe_thresholds.json"
    probe_file.write_text("{}", encoding="utf-8")
    legacy_ml = tmp_path / "legacy_triage.json"
    legacy_probe = tmp_path / "legacy_probe.json"

    v2 = ReleaseManifest(
        release_id="s28_n22",
        policy_schema_version=2,
        model_tiers={"fast": "kuebiko-sft:s28", "narrative": "kuebiko-sft:n22"},
        flags={"SPOTLIGHT_EVENT_DIVERSE_L1": "1"},
        ml_model_dir=str(rel_dir),
        probe_thresholds_path=str(probe_file),
        feature_models_allowlist=("kuebiko-sft:s28",),
        kb_fact_card_steps=("severity_axes", "judgment_classify"),
        trained_policy_shas={"summarizer_rubric": "abc123"},
    )
    with release_manifest_scope(v2) as pinned:
        assert pinned == v2
        assert active_release_manifest() == v2
        assert resolve_policy_schema_version() == 2
        assert resolve_release_flag("SPOTLIGHT_EVENT_DIVERSE_L1", "0") == "1"
        assert resolve_release_flag("UNLISTED_FLAG", "0") == "0"
        assert resolve_model_tier_override("fast", "old") == "kuebiko-sft:s28"
        assert resolve_ml_artifact_path("triage_model.json", legacy_path=legacy_ml) == ml_file
        assert resolve_ml_artifact_path("missing.json", legacy_path=legacy_ml) == legacy_ml
        assert resolve_probe_thresholds_path(legacy_path=legacy_probe) == probe_file

        # Emergency kill switch RELEASE_MANIFEST_FORCE_V1=1 overrides even pinned v2 scope!
        monkeypatch.setenv("RELEASE_MANIFEST_FORCE_V1", "1")
        assert active_release_manifest() == DEFAULT_V1_MANIFEST
        assert resolve_policy_schema_version() == 1
        assert resolve_release_flag("SPOTLIGHT_EVENT_DIVERSE_L1", "0") == "0"
        assert resolve_model_tier_override("fast", "old") == "old"
        assert resolve_ml_artifact_path("triage_model.json", legacy_path=legacy_ml) == legacy_ml
        assert resolve_probe_thresholds_path(legacy_path=legacy_probe) == legacy_probe

    monkeypatch.delenv("RELEASE_MANIFEST_FORCE_V1", raising=False)
    assert active_release_manifest() == DEFAULT_V1_MANIFEST
