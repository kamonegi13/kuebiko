"""生成 Step × 失敗の型の関門登録簿 (AN-13 / M13)。

既存の関門と M13 の新規検査器を含む全体の地図。各生成 Step について 7 つの失敗の型ごとに
``"module:function"``・``NotApplicable(reason)``・``Missing(note)`` のいずれかを宣言する。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from src.content_gates.spec import FailureMode
from src.tools.model_tiers import Step


@dataclass(frozen=True)
class NotApplicable:
    """この Step × 失敗の型に関門が要らない理由。"""

    reason: str


@dataclass(frozen=True)
class Missing:
    """未実装または判定待ちの不足欄。"""

    note: str


GateEntry = str | NotApplicable | Missing

#: 登録簿がカバーする 7 つの失敗の型 (AN-13 の表の列)
FAILURE_MODES: tuple[FailureMode, ...] = (
    "fabricated_id",
    "wrong_number",
    "unsupported",
    "wrong_subject",
    "repetition",
    "copied",
    "format",
)

#: 登録簿がカバーする文章生成 Step 一覧 (AN-13 の表の行)
GENERATING_STEPS: tuple[Step, ...] = (
    Step.ARTICLE_SUMMARY,
    Step.ARTICLE_TRANSLATE,
    Step.EVENT_NEWS,
    Step.DIGEST_DEEP_DIVE,
    Step.PIR_DAILY_FOCUS,
    Step.PIR_SPOTLIGHT,
    Step.DETECT_CLAIM_WRITE,
    Step.SYNTHESIS_ANALYSIS,
    Step.SYNTHESIS_NARRATIVE,
    Step.ASSISTANT_CHAT,
)

GATES: Mapping[Step, Mapping[FailureMode, GateEntry]] = {
    Step.ARTICLE_SUMMARY: {
        "fabricated_id": "src.pipeline.summary_identifier_check:record_summary_identifier_shadow",
        # 範囲注記 (S5): 本関数が防ぐのは event_date の年誤補完であり、数値誤り全般ではない。
        "wrong_number": "src.pipeline.summary:resolve_missing_year_event_date",
        "unsupported": "src.pipeline.denied_body_grounding:clamp_denied_summary",
        "wrong_subject": Missing(
            "旧主題被害関門は撤去済。L1 article_victims 駆動の ALERT_DEMOTION_V2 (shadow) へ"
            "移行中 (2027-01-08 昇格判定)"
        ),
        "repetition": "src.content_gates.article_fields:fallback_looped_title",
        "copied": NotApplicable("記事要約は内部表示用"),
        "format": "src.content_gates.article_fields:check_omission_remarks",
    },
    Step.ARTICLE_TRANSLATE: {
        "fabricated_id": "src.cti.translation_fidelity:detect_garbling",
        "wrong_number": "src.cti.translation_fidelity:find_suspicious_numbers",
        "unsupported": NotApplicable("原文に拘束される全訳"),
        "wrong_subject": NotApplicable("原文に拘束される全訳"),
        "repetition": "src.cti.body_translator:find_echo_match",
        "copied": NotApplicable("全訳のため対象外"),
        "format": "src.cti.body_translator:broken_translation_reason",
    },
    Step.EVENT_NEWS: {
        "fabricated_id": "src.eventnews.identifier_gate:verify_draft",
        "wrong_number": "src.content_gates.event_supersede:count_supersede_hits",
        "unsupported": "src.eventnews.v8_gate:apply_v8_gate",
        "wrong_subject": "src.eventnews.v8_gate:apply_v8_gate",
        "repetition": "src.eventnews.list_dedup:dedup_draft",
        "copied": "src.eventnews.verbatim:transcribed_lines",
        "format": "src.eventnews.draft_fixes:apply_draft_fixes",
    },
    Step.DIGEST_DEEP_DIVE: {
        "fabricated_id": "src.content_gates.generation_checks:recap_identifier_hits",
        "wrong_number": "src.digest.point_grounding:ground_points",
        "unsupported": "src.digest.point_grounding:ground_points",
        "wrong_subject": NotApplicable("週次総括の深掘り要約"),
        "repetition": "src.digest.llm_digest:has_point_repetition",
        "copied": NotApplicable("材料が自前の要約で、記事本文を渡していない"),
        "format": NotApplicable("構造化スキーマで固定"),
    },
    Step.PIR_DAILY_FOCUS: {
        "fabricated_id": "src.spotlight.identifier_check:find_unsupported_identifiers",
        "wrong_number": "src.content_gates.generation_checks:focus_number_hits",
        "unsupported": NotApplicable(
            "不採用確定により撤去 (2027-01-01、誤発火 0/57・裏付けなし文ほぼ無し)"
        ),
        "wrong_subject": NotApplicable("単一 PIR に絞った要点"),
        "repetition": "src.content_gates.generation_checks:focus_repetition_hits",
        "copied": NotApplicable("材料が自前の要約で、記事本文を渡していない"),
        "format": NotApplicable("短文要点のみ"),
    },
    Step.PIR_SPOTLIGHT: {
        "fabricated_id": "src.spotlight.identifier_check:find_unsupported_identifiers",
        "wrong_number": "src.content_gates.generation_checks:spotlight_number_hits",
        "unsupported": "src.spotlight.staged:check_and_render",
        "wrong_subject": NotApplicable("単一 PIR の縦断レポート"),
        "repetition": "src.spotlight.repetition_guard:guard_spotlight_text",
        "copied": NotApplicable("複数記事の縦断統合"),
        "format": NotApplicable("構造化スキーマで固定"),
    },
    Step.DETECT_CLAIM_WRITE: {
        "fabricated_id": "src.content_gates.generation_checks:ledger_identifier_hits",
        "wrong_number": "src.assessment.revision_grounding:gate_analysis",
        "unsupported": "src.assessment.claim_guard:guard_claim",
        "wrong_subject": "src.assessment.claim_guard:apply_subject_gate",
        "repetition": NotApplicable("1文の結論文のみ"),
        "copied": NotApplicable("1文の結論文のみ"),
        "format": "src.assessment.claim_guard:log_internal_claim",
    },
    Step.SYNTHESIS_ANALYSIS: {
        "fabricated_id": "src.content_gates.generation_checks:ledger_identifier_hits",
        "wrong_number": "src.assessment.revision_grounding:gate_analysis",
        "unsupported": "src.content_gates.ledger_escalation:escalation_evidence_hits",
        "wrong_subject": "src.assessment.claim_guard:apply_subject_gate",
        "repetition": NotApplicable("台帳 ACH の構造化出力"),
        "copied": NotApplicable("台帳 ACH の構造化出力"),
        "format": "src.assessment.claim_guard:log_internal_claim",
    },
    Step.SYNTHESIS_NARRATIVE: {
        "fabricated_id": "src.content_gates.generation_checks:synthesis_identifier_hits",
        "wrong_number": "src.synthesis.grounded.overall_gates:gate_one",
        "unsupported": "src.synthesis.grounded.overall_gates:gate_note",
        "wrong_subject": "src.synthesis.grounded.pattern_gates:subjects_missing",
        "repetition": "src.synthesis.text_guard:collapse_repetition",
        "copied": NotApplicable("判定サマリの統合"),
        "format": "src.synthesis.grounded.pattern_gates:has_banned",
    },
    Step.ASSISTANT_CHAT: {
        "fabricated_id": "src.content_gates.chat_answer:unsupported_in_answer",
        "wrong_number": "src.content_gates.chat_answer:unsupported_in_answer",
        "unsupported": NotApplicable("検証役のモデルが無いと判定できない"),
        "wrong_subject": NotApplicable("対話応答"),
        "repetition": NotApplicable("対話応答"),
        "copied": NotApplicable("対話応答"),
        "format": NotApplicable("対話応答"),
    },
}
