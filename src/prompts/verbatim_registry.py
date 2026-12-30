"""WF-3-00a: 非 DB 維持・fallback プロンプト群の ``layout="verbatim"`` 登録簿とバイト一致移管。

02b §1.1〜§1.2 に定義された全非 DB 維持・fallback ``prompt_id`` を ``EnvelopeSpec`` へ登録し、
``PromptEnvelope(layout="verbatim", verbatim_segments=(...,))`` 経由で **100% バイト完全一致**
のまま ``AssembledPrompt`` へ包含する (H-1・B-6)。
"""

from __future__ import annotations

from src.prompts.envelope import (
    AssembledPrompt,
    EnvelopeSpec,
    PromptEnvelope,
    assemble_prompt,
    get_envelope_spec,
    register_envelope_spec,
)

#: 非 DB 維持・fallback プロンプト群 (02b §1.1〜§1.2 全 20 prompt_id)。
NON_DB_VERBATIM_SPECS: tuple[EnvelopeSpec, ...] = (
    # --- 生 .j2 fallback / 補助 (6) ---
    EnvelopeSpec(
        prompt_id="event_news_refine_v7",
        step="event_news",
        pattern="P3",
        layout="verbatim",
        expects_citations=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="event_news_refine_v8",
        step="event_news",
        pattern="P3",
        layout="verbatim",
        expects_citations=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="detect_ml_select",
        step="synthesis_detect",
        pattern="P4",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="claim_rewrite",
        step="ledger_ach_aux",
        pattern="P4",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="claim_direction_rewrite",
        step="ledger_ach_aux",
        pattern="P4",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="render_v9",
        step="synthesis_narrative",
        pattern="P1",
        layout="verbatim",
        schedule_cadence="daily",
    ),
    # --- Python 固定・プローブ・翻訳系 (14) ---
    EnvelopeSpec(
        prompt_id="geo_rescue_judge",
        step="geo_rescue_judge",
        pattern="P2",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="thin_body_judge",
        step="thin_body_judge",
        pattern="P1",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="article_translate_body",
        step="article_translate",
        pattern="P4",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="article_translate_title",
        step="article_translate",
        pattern="P4",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="victim_record",
        step="victim_record",
        pattern="P1",
        layout="verbatim",
        schedule_cadence="ondemand",
    ),
    EnvelopeSpec(
        prompt_id="event_kind",
        step="event_kind",
        pattern="P1",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="pair_judge",
        step="pair_judge",
        pattern="P2",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="org_identity_judge",
        step="org_identity_judge",
        pattern="P1",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="dedup_cluster_judge",
        step="dedup_cluster_judge",
        pattern="P1",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="pir_focus_claim_judge",
        step="pir_focus_claim_judge",
        pattern="P2",
        layout="verbatim",
        schedule_cadence="daily",
    ),
    EnvelopeSpec(
        prompt_id="assign_evidence_judge",
        step="assign_evidence_judge",
        pattern="P2",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="subject_harm_judge",
        step="subject_harm_judge",
        pattern="P1",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="claim_support_judge",
        step="claim_support_judge",
        pattern="P1",
        layout="verbatim",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="actor_sync",
        step="actor_sync",
        pattern="P1",
        layout="verbatim",
        schedule_cadence="weekly",
    ),
)

#: 生 .j2 相対パス -> verbatim prompt_id の写像。
VERBATIM_TEMPLATE_PROMPT_IDS: dict[str, str] = {
    "eventnews/refine_v7.j2": "event_news_refine_v7",
    "eventnews/refine_v8.j2": "event_news_refine_v8",
    "synthesis/detect_ml_select.j2": "detect_ml_select",
    "synthesis/claim_rewrite.j2": "claim_rewrite",
    "synthesis/claim_direction_rewrite.j2": "claim_direction_rewrite",
    "synthesis/render_v9.j2": "render_v9",
}


def register_non_db_verbatim_specs() -> None:
    """全非 DB verbatim EnvelopeSpec を登録簿へ登録する (冪等)。"""
    for spec in NON_DB_VERBATIM_SPECS:
        register_envelope_spec(spec)


def wrap_verbatim(
    prompt_id: str,
    text: str,
    *,
    system_text: str | None = None,
    policy_ref: str = "",
) -> AssembledPrompt:
    """既存プロンプト文字列を ``layout="verbatim"`` で 100% バイト完全一致のまま包含する。"""
    register_non_db_verbatim_specs()
    spec = get_envelope_spec(prompt_id)
    if spec is None:
        raise KeyError(f"unregistered verbatim prompt_id={prompt_id!r}")
    if spec.layout != "verbatim":
        raise ValueError(f"prompt_id={prompt_id!r} has layout={spec.layout!r}, expected 'verbatim'")
    env = PromptEnvelope(
        prompt_id=spec.prompt_id,
        step=spec.step,
        layout="verbatim",
        policy_text="",
        policy_ref=policy_ref or f"verbatim:{spec.prompt_id}",
        system_text=system_text,
        verbatim_segments=(text,),
    )
    return assemble_prompt(env)


def verbatim_prompt_id_for_template(template_name: str) -> str | None:
    """生 .j2 テンプレート名に対応する verbatim prompt_id を返す (未対象は None)。"""
    return VERBATIM_TEMPLATE_PROMPT_IDS.get(template_name)


# import 時に登録簿を最新化 (冪等・副作用はメモリ登録簿のみ)
register_non_db_verbatim_specs()

__all__ = [
    "NON_DB_VERBATIM_SPECS",
    "VERBATIM_TEMPLATE_PROMPT_IDS",
    "register_non_db_verbatim_specs",
    "verbatim_prompt_id_for_template",
    "wrap_verbatim",
]
