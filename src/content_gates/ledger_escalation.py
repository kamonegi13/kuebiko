"""CT-07 (a) 台帳の「拡大 (escalated)」に新しい支持の証拠を求める決定論内容関門 (M13)。"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from src.content_gates.spec import CheckHit, CheckSpec
from src.synthesis.grounded.estimate import EvidenceItem

SPEC_LEDGER_ESCALATION = CheckSpec(
    name="ledger_escalation_evidence",
    product="synthesis_analysis",
    fields=("delta_type",),
    failure="unsupported",
    compares="「拡大」と、今回の新しい支持の証拠",
    action="fallback",
    mode_env="LEDGER_ESCALATION_EVIDENCE",
    where="src.assessment.stateful:build_estimate_stateful",
    checker="src.content_gates.ledger_escalation:escalation_evidence_hits",
)


def has_new_support(evidence: Sequence[EvidenceItem], new_aids: Collection[str]) -> bool:
    """今回の新規記事 (``new_aids``) の中に ``polarity == 'supports'`` の証拠が 1 件以上あるか。"""
    return any(e.polarity == "supports" and e.article_id in new_aids for e in evidence)


def escalation_evidence_hits(
    delta_without_check: str,
    evidence: Sequence[EvidenceItem],
    new_aids: Collection[str],
    *,
    after_delta: str | None = None,
) -> list[CheckHit]:
    """新しい支持の証拠が無いのに ``escalated`` となった改訂を検出して返す。"""
    if delta_without_check != "escalated":
        return []
    if has_new_support(evidence, new_aids):
        return []
    return [
        CheckHit(
            field_name="delta_type",
            rule="escalation_without_new_support",
            before="escalated",
            after=after_delta,
            detail=f"new_aids={len(new_aids)} new_supports=0",
        )
    ]
