"""モデル成果物の出どころ照合 (src/tools/artifact_models.py) の単体テスト (M10 / LM-09)。"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from src.tools.artifact_models import (
    ALLOWED,
    ARTIFACT_SPECS,
    DEFAULT_MODELS_DIR,
    EXCLUDED,
    find_artifact_mismatches,
)
from src.tools.model_registry import RESIDENT_SLOTS
from src.tools.model_tiers import BUILTIN_MODEL_TIERS, STEP_REGISTRY, Step, Tier


def _resolve_resident(step: Step) -> str:
    tier = STEP_REGISTRY[step].tier
    if tier is Tier.NARRATIVE:
        return RESIDENT_SLOTS["N"]
    return RESIDENT_SLOTS["S"]


def _resolve_builtin_embedding() -> str:
    return BUILTIN_MODEL_TIERS[Tier.EMBEDDING.value]


def test_every_model_file_is_listed_or_excluded() -> None:
    """config/models/*.json は ARTIFACT_SPECS か EXCLUDED のどちらかに必ず載る。"""
    listed = {spec.file for spec in ARTIFACT_SPECS}
    on_disk = {p.name for p in DEFAULT_MODELS_DIR.glob("*.json")}
    unknown = sorted(on_disk - listed - EXCLUDED)
    assert unknown == [], f"ARTIFACT_SPECS / EXCLUDED に未登録のモデル成果物: {unknown}"


def test_shipped_models_match_resident_slots(monkeypatch: pytest.MonkeyPatch) -> None:
    """出荷済みのモデル成果物は常駐スロットと一致する (期限内の許可分は除く)。"""
    monkeypatch.setenv("DECISION_PROBE_GEMMA4_FORMAT", "1")
    monkeypatch.setenv("PIR_FOCUS_CLAIM_GATE", "shadow")
    monkeypatch.setenv("EVENTNEWS_ORG_IDENTITY", "shadow")
    monkeypatch.setenv("SUBJECT_HARM_GATE", "shadow")

    mismatches = find_artifact_mismatches(
        _resolve_resident,
        resolve_embedding=_resolve_builtin_embedding,
        models_dir=DEFAULT_MODELS_DIR,
        today=date(2026, 12, 28),
    )
    unallowed = [m for m in mismatches if m.allowed_until is None]
    assert unallowed == [], f"許可されていないモデル成果物の不一致: {unallowed}"


def test_allowed_mismatch_expires(tmp_path: Path) -> None:
    """ALLOWED の期限内は allowed_until が付き、期限を過ぎると未許可 (None) になる。"""
    (tmp_path / "geo_rescue_model.json").write_text(
        json.dumps(
            {
                "probe_model": "kuebiko-sft:s26r",
                "embedding_model": "snowflake-arctic-embed2",
            }
        ),
        encoding="utf-8",
    )
    deadline = ALLOWED[("geo_rescue_model.json", "probe_model")]

    before = find_artifact_mismatches(
        lambda _s: "kuebiko-sft:s27det28c",
        resolve_embedding=lambda: "snowflake-arctic-embed2",
        models_dir=tmp_path,
        today=deadline,
    )
    assert before and all(m.allowed_until == deadline for m in before)

    after = find_artifact_mismatches(
        lambda _s: "kuebiko-sft:s27det28c",
        resolve_embedding=lambda: "snowflake-arctic-embed2",
        models_dir=tmp_path,
        today=date(deadline.year, deadline.month, deadline.day).fromordinal(
            deadline.toordinal() + 1
        ),
    )
    assert after and all(m.allowed_until is None for m in after)


def test_enforced_nli3_missing_threshold_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PIR_FOCUS_CLAIM_FORM=nli3 かつ GATE=1 で nli3_a 項が欠けると不一致として検出する。"""
    (tmp_path / "probe_thresholds.json").write_text(
        json.dumps(
            {
                "kuebiko-sft:s27det28c@gemma4": {
                    "thin_body_judge": {"main": 0.22},
                    "pir_focus_claim_judge": {"main": 0.96},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("DECISION_PROBE_GEMMA4_FORMAT", "1")
    monkeypatch.setenv("PIR_FOCUS_CLAIM_FORM", "nli3")
    monkeypatch.setenv("PIR_FOCUS_CLAIM_GATE", "1")
    monkeypatch.setenv("EVENTNEWS_ORG_IDENTITY", "shadow")
    monkeypatch.setenv("SUBJECT_HARM_GATE", "shadow")

    mismatches = find_artifact_mismatches(
        lambda _s: "kuebiko-sft:s27det28c",
        resolve_embedding=lambda: "snowflake-arctic-embed2",
        models_dir=tmp_path,
        today=date(2026, 12, 28),
    )
    assert any(
        m.file == "probe_thresholds.json"
        and m.key == "pir_focus_claim_judge/nli3_a"
        and m.built_for == ""
        and m.allowed_until is None
        for m in mismatches
    )


def test_models_monitor_emits_artifact_mismatch_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.ops.monitors import models as models_monitor
    from src.storage.run_history import RunHistoryRepository
    from src.tools import artifact_models

    repo = RunHistoryRepository(db_path=tmp_path / "m.db")
    monkeypatch.setattr(
        artifact_models,
        "check_live_artifact_mismatches",
        lambda **_kw: [
            artifact_models.ArtifactMismatch(
                file="pair_judge_v3.json",
                key="kinds_model",
                built_for="kuebiko-sft:s26r",
                assigned="kuebiko-sft:s27det28c",
                allowed_until=None,
            )
        ],
    )
    findings = models_monitor.check_models(repo, datetime(2026, 12, 28, tzinfo=UTC))
    by_key = {f.key: f for f in findings}
    assert "models.artifact_mismatch" in by_key
    assert by_key["models.artifact_mismatch"].severity == "warn"
    assert by_key["models.artifact_mismatch"].detail["count"] == 1
