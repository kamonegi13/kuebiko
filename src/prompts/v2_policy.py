"""WF-3-00b2: DB 依存維持・fallback および five_slot プロンプトの v2 登録・読込・SHA 算出。

- 02b §1.1〜§1.2 の全 DB 管理プロンプト（維持・fallback 6 本＋five_slot 9 本）を
  ``EnvelopeSpec`` へ登録する。
- ``triage_geo_rescue_rubric`` は v2 初回読込時に v1 ``triage_rubric`` から自動 seed する (B-3)。
- ``compute_policy_sha`` は ``trained_policy_shas`` と M3 ``prompt.policy_drift`` 監視の
  共通 SHA-256 実装 (SSoT)。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from src.prompts.envelope import (
    EnvelopeSpec,
    get_envelope_spec,
    register_envelope_spec,
)
from src.storage import config_store
from src.storage.config_schema_v2 import (
    TRIAGE_GEO_RESCUE_CONFIG_KEY,
    PolicyDocumentV2,
    validate_v2_policy_text,
)

#: DB 依存維持・fallback プロンプト (verbatim, 6 本) + five_slot DB プロンプト (9 本)。
DB_ENVELOPE_SPECS: tuple[EnvelopeSpec, ...] = (
    # --- DB 依存維持・fallback (layout="verbatim") ---
    EnvelopeSpec(
        prompt_id="triage_geo_rescue",
        step="triage_geo_rescue",
        pattern="P1",
        layout="verbatim",
        policy_config_key=TRIAGE_GEO_RESCUE_CONFIG_KEY,
        policy_format="flat",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="ioc_llm_verifier",
        step="ioc_llm_verify",
        pattern="P4",
        layout="verbatim",
        policy_config_key="ioc_verify_rubric",
        policy_format="flat",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="deep_dive_rubric",
        step="digest_deep_dive_select",
        pattern="P3",
        layout="verbatim",
        policy_config_key="deep_dive_rubric",
        policy_format="flat",
        schedule_cadence="weekly",
    ),
    EnvelopeSpec(
        prompt_id="pir_spotlight",
        step="pir_spotlight",
        pattern="P2",
        layout="verbatim",
        policy_config_key="pir_spotlight_rubric",
        policy_format="flat",
        expects_citations=True,
        schedule_cadence="daily",
    ),
    EnvelopeSpec(
        prompt_id="detect_new",
        step="synthesis_detect",
        pattern="P4",
        layout="verbatim",
        policy_config_key="detect_new_rubric",
        policy_format="flat",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="nominate",
        step="synthesis_detect",
        pattern="P4",
        layout="verbatim",
        policy_config_key="nominate_rubric",
        policy_format="flat",
        schedule_cadence="hourly",
    ),
    # --- DB 依存 five_slot プロンプト ---
    EnvelopeSpec(
        prompt_id="summarizer",
        step="article_summary",
        pattern="P1",
        layout="five_slot",
        policy_config_key="summarizer_rubric",
        policy_format="field_rubric",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="triage",
        step="triage",
        pattern="P1",
        layout="five_slot",
        policy_config_key="triage_rubric",
        policy_format="flat",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="judgment_classifier",
        step="judgment_classify",
        pattern="P1",
        layout="five_slot",
        policy_config_key="judgment_rubric",
        policy_format="flat",
        requires_evidence_texts=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="pir_daily_focus",
        step="pir_daily_focus",
        pattern="P1",
        layout="five_slot",
        policy_config_key="pir_daily_focus_rubric",
        policy_format="flat",
        schedule_cadence="daily",
    ),
    EnvelopeSpec(
        prompt_id="ground_ach",
        step="ledger_ach_aux",
        pattern="P4",
        layout="five_slot",
        policy_config_key="ground_ach_rubric",
        policy_format="flat",
        expects_citations=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="ground_incremental",
        step="synthesis_analysis",
        pattern="P4",
        layout="five_slot",
        policy_config_key="ground_incremental_rubric",
        policy_format="flat",
        expects_citations=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="adversarial",
        step="ledger_ach_aux",
        pattern="P4",
        layout="five_slot",
        policy_config_key="adversarial_rubric",
        policy_format="flat",
        expects_citations=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="weekly_recap_v3",
        step="digest_deep_dive",
        pattern="P3",
        layout="five_slot",
        policy_config_key="weekly_recap_rubric",
        policy_format="flat",
        expects_citations=True,
        schedule_cadence="weekly",
    ),
    EnvelopeSpec(
        prompt_id="pir_llm_judge",
        step="pir_llm_judge",
        pattern="P2",
        layout="five_slot",
        policy_config_key="pir_llm_judge_rubric",
        policy_format="flat",
        requires_evidence_texts=True,
        schedule_cadence="hourly",
    ),
)


def register_db_envelope_specs() -> None:
    """全 DB 依存プロンプトの EnvelopeSpec を登録する (冪等)。"""
    for spec in DB_ENVELOPE_SPECS:
        register_envelope_spec(spec)


def compute_policy_sha(payload: Any) -> str:
    """ポリシーペイロードの決定論的 SHA-256 (先頭 16 桁 hex) を返す。"""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def seed_triage_geo_rescue_from_v1(*, note: str = "auto-seed from v1 triage_rubric") -> int | None:
    """v2 ``triage_geo_rescue_rubric`` 未登録時に v1 ``triage_rubric`` から自動 seed (B-3)。"""
    existing = config_store.get_config(TRIAGE_GEO_RESCUE_CONFIG_KEY, schema_version=2)
    if existing is not None:
        return None
    v1_triage = config_store.get_config("triage_rubric", schema_version=1)
    if v1_triage is None:
        return None
    if isinstance(v1_triage, dict) and isinstance(v1_triage.get("sections"), list):
        parts = [
            str(sec.get("body", "") or sec.get("text", "") or "")
            for sec in v1_triage["sections"]
            if isinstance(sec, dict)
        ]
        policy_text = "\n\n".join(p for p in parts if p.strip())
    else:
        policy_text = json.dumps(v1_triage, ensure_ascii=False)
    doc = PolicyDocumentV2(
        prompt_id="triage_geo_rescue",
        policy_text=policy_text,
    )
    return config_store.save_config(
        TRIAGE_GEO_RESCUE_CONFIG_KEY,
        doc.model_dump(),
        schema_version=2,
        note=note,
    )


def load_v2_policy(prompt_id: str) -> PolicyDocumentV2 | dict[str, Any] | None:
    """登録済み DB プロンプトの ``schema_version=2`` ペイロードを返す。"""
    register_db_envelope_specs()
    spec = get_envelope_spec(prompt_id)
    if spec is None or not spec.policy_config_key:
        raise KeyError(f"prompt_id={prompt_id!r} has no DB policy_config_key")
    if spec.policy_config_key == TRIAGE_GEO_RESCUE_CONFIG_KEY:
        raw = config_store.get_config(spec.policy_config_key, schema_version=2)
        if raw is None:
            seed_triage_geo_rescue_from_v1()
            raw = config_store.get_config(spec.policy_config_key, schema_version=2)
    else:
        raw = config_store.get_config(spec.policy_config_key, schema_version=2)
    if raw is None:
        return None
    if spec.policy_format == "field_rubric":
        return dict(raw) if isinstance(raw, dict) else None
    return PolicyDocumentV2.model_validate(raw)


def save_v2_policy(
    prompt_id: str,
    policy_text: str,
    *,
    note: str = "",
) -> int:
    """``PolicyDocumentV2`` を変数検査つきで ``schema_version=2`` として DB 保存する。"""
    register_db_envelope_specs()
    spec = get_envelope_spec(prompt_id)
    if spec is None or not spec.policy_config_key:
        raise KeyError(f"prompt_id={prompt_id!r} has no DB policy_config_key")
    if spec.policy_format == "field_rubric":
        raise ValueError(
            f"prompt_id={prompt_id!r} uses structured field_rubric; use summarizer rubric API"
        )
    doc = PolicyDocumentV2(prompt_id=prompt_id, policy_text=policy_text)
    payload = doc.model_dump()
    validate_v2_policy_text(spec.policy_config_key, payload, schema_version=2)
    return config_store.save_config(
        spec.policy_config_key,
        payload,
        schema_version=2,
        note=note or f"save v2 policy ({prompt_id})",
    )


register_db_envelope_specs()

__all__ = [
    "DB_ENVELOPE_SPECS",
    "compute_policy_sha",
    "load_v2_policy",
    "register_db_envelope_specs",
    "save_v2_policy",
    "seed_triage_geo_rescue_from_v1",
]
