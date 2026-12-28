"""内容の関門 (M13) の登録簿。"""

from __future__ import annotations

from src.content_gates.article_fields import SPEC_OMISSION_REMARK, SPEC_TITLE_LOOP
from src.content_gates.spec import CheckSpec

CHECKS: tuple[CheckSpec, ...] = (
    SPEC_TITLE_LOOP,
    SPEC_OMISSION_REMARK,
)
