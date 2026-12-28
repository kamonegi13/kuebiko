"""内容の関門 (M13) の登録簿。"""

from __future__ import annotations

from src.content_gates.article_fields import (
    SPEC_EVENT_WEEKDAY,
    SPEC_OMISSION_REMARK,
    SPEC_TITLE_LOOP,
)
from src.content_gates.chat_answer import SPEC_CHAT_ANSWER
from src.content_gates.event_supersede import SPEC_CAVEAT_ASOF, SPEC_COUNT_SUPERSEDE
from src.content_gates.generation_checks import (
    SPEC_FOCUS_NUMBER,
    SPEC_FOCUS_REPETITION,
    SPEC_LEDGER_IDENTIFIER,
    SPEC_RECAP_IDENTIFIER,
    SPEC_SPOTLIGHT_NUMBER,
    SPEC_SYNTHESIS_IDENTIFIER,
)
from src.content_gates.ledger_escalation import SPEC_LEDGER_ESCALATION
from src.content_gates.spec import CheckSpec

CHECKS: tuple[CheckSpec, ...] = (
    SPEC_TITLE_LOOP,
    SPEC_OMISSION_REMARK,
    SPEC_EVENT_WEEKDAY,
    SPEC_COUNT_SUPERSEDE,
    SPEC_CAVEAT_ASOF,
    SPEC_LEDGER_ESCALATION,
    SPEC_CHAT_ANSWER,
    SPEC_RECAP_IDENTIFIER,
    SPEC_FOCUS_NUMBER,
    SPEC_FOCUS_REPETITION,
    SPEC_SPOTLIGHT_NUMBER,
    SPEC_LEDGER_IDENTIFIER,
    SPEC_SYNTHESIS_IDENTIFIER,
)
