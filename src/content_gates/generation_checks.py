"""AN-13 生成物ごとの不足関門 (G2・G3・G5〜G8、M13 枠組み)。"""

from __future__ import annotations

from src.content_gates.spec import CheckHit, CheckSpec
from src.spotlight.identifier_check import STRICT_KINDS, find_unsupported_identifiers

SPEC_RECAP_IDENTIFIER = CheckSpec(
    name="recap_identifier",
    product="digest_deep_dive",
    fields=("points",),
    failure="fabricated_id",
    compares="深掘り要点の識別子と元記事の連結",
    action="observe",
    mode_env="RECAP_IDENTIFIER_CHECK",
    where="src.digest.llm_digest:_generate_point_sections",
    checker="src.content_gates.generation_checks:recap_identifier_hits",
)


def recap_identifier_hits(
    point_text: str,
    source_text: str,
    *,
    field_name: str = "points",
) -> list[CheckHit]:
    """G2: 深掘り要点に含まれる識別子のうち元記事に無いものを検出する。"""
    if not point_text:
        return []
    unsupported = find_unsupported_identifiers(point_text, source_text, kinds=STRICT_KINDS)
    if not unsupported:
        return []
    return [
        CheckHit(
            field_name=field_name,
            rule="unsupported_identifier",
            before=point_text,
            after=None,
            detail=f"n={len(unsupported)} first={unsupported[0].raw[:40]}",
        )
    ]
