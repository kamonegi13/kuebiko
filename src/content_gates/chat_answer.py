"""M13 / AN-13 対話回答 (ASSISTANT_CHAT) の識別子・数値の裏付け検査器。"""

from __future__ import annotations

from src.content_gates.spec import CheckHit, CheckSpec
from src.eventnews.fact_anchor import unsupported_numbers
from src.spotlight.identifier_check import STRICT_KINDS, find_unsupported_identifiers

SPEC_CHAT_ANSWER = CheckSpec(
    name="chat_answer",
    product="assistant_chat",
    fields=("answer",),
    failure="fabricated_id",
    compares="回答の識別子と数値と、ツールの結果と質問",
    action="prefix",
    mode_env="ASSISTANT_ANSWER_CHECK",
    where="src.assistant.orchestrator:chat_turn",
    checker="src.content_gates.chat_answer:unsupported_in_answer",
)

_MAX_LISTED_VALUES = 8


def unsupported_in_answer(
    answer: str,
    tool_results: str,
    message: str,
) -> list[CheckHit]:
    """回答に含まれる識別子・数値のうち、ツール結果と質問に見当たらないものを検出する。"""
    if not answer:
        return []
    reference = f"{tool_results}\n{message}"
    bad_ids = find_unsupported_identifiers(answer, reference, kinds=STRICT_KINDS)
    bad_nums = sorted(unsupported_numbers(answer, reference))
    values: list[str] = []
    seen: set[str] = set()
    for ident in bad_ids:
        tok = ident.raw
        if tok not in seen:
            seen.add(tok)
            values.append(tok)
    for num in bad_nums:
        if num not in seen:
            seen.add(num)
            values.append(num)
    if not values:
        return []
    listed = ", ".join(values[:_MAX_LISTED_VALUES])
    after = f"{answer}\n\n(ツールの結果で確認できない値: {listed})"
    return [
        CheckHit(
            field_name="answer",
            rule="unsupported_value",
            before=answer,
            after=after,
            detail=f"ids={len(bad_ids)} nums={len(bad_nums)}",
        )
    ]
