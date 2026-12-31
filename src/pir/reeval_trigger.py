"""PIR 変更時の過去 7 日差分再評価トリガ (Phase 1-06b)。

``POST /api/v1/pir/save`` / ``toggle`` / ``delete`` 完了時に呼び出し、
過去 7 日間の投稿済記事に対して対象 PIR の決定論 ``article_entities(entity_type='pir')``
を即時再同期する (LLM 不使用・同期軽量実行またはバックグラウンド実行可能)。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from src.logging_config import get_logger
from src.pir.evaluator import evaluate_pir_matches
from src.pir.models import Pir

_log = get_logger(__name__)

DEFAULT_REEVAL_LOOKBACK_DAYS = 7


@dataclass(frozen=True)
class PirReevalResult:
    """PIR 7 日差分再評価の結果。"""

    pir_id: str
    lookback_days: int
    removed_entities: int
    added_entities: int


def refresh_pir_entities_window(
    repo: Any,
    pir: Pir | None,
    *,
    pir_id: str,
    lookback_days: int = DEFAULT_REEVAL_LOOKBACK_DAYS,
    now: datetime | None = None,
) -> PirReevalResult:
    """過去 ``lookback_days`` 日の記事について ``pir_id`` の ``article_entities`` を再同期する。

    - ``pir`` が None / ``enabled=False`` なら窓内の既存 ``pir`` エンティティを削除のみ行う。
    - ``pir`` が有効なら ``evaluate_pir_matches`` で再評価し、窓内エンティティを差分入替する。
    """
    at = now or datetime.now(UTC)
    since_iso = (at - timedelta(days=max(1, lookback_days))).isoformat()

    with repo._connect() as conn:  # noqa: SLF001
        cur = conn.execute(
            "DELETE FROM article_entities "
            "WHERE entity_type = 'pir' AND value = ? "
            "AND article_id IN ("
            "  SELECT article_id FROM articles WHERE created_at >= ?"
            ")",
            (pir_id, since_iso),
        )
        removed = int(cur.rowcount or 0)

    added = 0
    if pir is not None and pir.enabled:
        matches = evaluate_pir_matches(pir, repo=repo, lookback_hours=lookback_days * 24)
        for m in matches:
            repo.add_article_entities(m.article_id, [("pir", pir.id)])
            added += 1

    _log.info(
        "pir_window_reevaluated",
        pir_id=pir_id,
        lookback_days=lookback_days,
        removed=removed,
        added=added,
    )
    return PirReevalResult(
        pir_id=pir_id,
        lookback_days=lookback_days,
        removed_entities=removed,
        added_entities=added,
    )


__all__ = [
    "DEFAULT_REEVAL_LOOKBACK_DAYS",
    "PirReevalResult",
    "refresh_pir_entities_window",
]
