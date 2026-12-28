"""内容の関門 (M13) の当たり記録と失敗記録。"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from src.content_gates.spec import CheckHit, CheckSpec, check_mode
from src.logging_config import get_logger

_log = get_logger(__name__)

EVENT = "content_gate_hit"
FAILED_EVENT = "content_gate_failed"
_DETAIL_MAX_CHARS = 80
_HASH_LEN = 12


def _before_hash(before: str) -> str:
    return hashlib.sha256(before.encode("utf-8")).hexdigest()[:_HASH_LEN]


def record_hits(
    spec: CheckSpec,
    item_ref: str,
    hits: Sequence[CheckHit],
    *,
    applied: bool,
) -> None:
    """当たり 1 件につき 1 行を構造化ログへ出す (文はハッシュのみ残す)。"""
    if not hits:
        return
    mode = check_mode(spec)
    for hit in hits:
        _log.info(
            EVENT,
            check=spec.name,
            product=spec.product,
            item_ref=item_ref,
            field_name=hit.field_name,
            rule=hit.rule,
            detail=hit.detail[:_DETAIL_MAX_CHARS],
            detail_hash=_before_hash(hit.before),
            action=spec.action,
            mode=mode,
            applied=applied,
        )


def record_failure(spec: CheckSpec, exc: BaseException) -> None:
    """検査器内の例外を記録する (生成自体は止めない)。"""
    _log.warning(
        FAILED_EVENT,
        check=spec.name,
        error_type=type(exc).__name__,
    )
