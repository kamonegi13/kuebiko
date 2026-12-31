"""事象訂正の自動伝播 (Correction Propagation、Phase 1-06a)。

統合取消 (``eventnews_merge_undo.py``)・遡及分割 (``retro_split_events.py``)・
L1 訂正 API の完了時に呼び出し、既存の列を再利用して下流を自動的に再生成待ちへ戻す:

- ``event_item_versions.invalidated_at``: 現在時刻を書き込み旧版を無効化 (未無効化行のみ)
- ``event_items.current_version``: ``0`` に戻して次サイクルの ``pending_items`` で再生成させる
- ``situation_evidence.assessed_at``: ``NULL`` に戻して次サイクルの台帳再評価対象にする

新テーブル・重複列は一切増やさない (設計 SSoT: ``02_detail_phase1_safety_and_core.md §2.3``)。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from src.logging_config import get_logger

_log = get_logger(__name__)
_CHUNK = 400


@dataclass(frozen=True)
class CorrectionPropagationResult:
    """訂正伝播の実行結果。"""

    invalidated_versions: int
    reset_event_items: int
    reset_evidence_rows: int
    reason: str


def propagate_event_correction(
    repo: Any,
    *,
    item_ids: Sequence[str] = (),
    article_ids: Sequence[str] = (),
    reason: str,
    now: datetime | None = None,
) -> CorrectionPropagationResult:
    """事象・記事の訂正を既存の無効化/再評価列へ伝播する。"""
    at = (now or datetime.now(UTC)).isoformat()
    uniq_items = list(dict.fromkeys(str(i).strip() for i in item_ids if str(i).strip()))
    uniq_articles = list(dict.fromkeys(str(a).strip() for a in article_ids if str(a).strip()))

    invalidated_versions = 0
    reset_event_items = 0
    reset_evidence_rows = 0

    if not uniq_items and not uniq_articles:
        return CorrectionPropagationResult(0, 0, 0, reason)

    with repo._connect() as conn:  # noqa: SLF001
        # 記事 ID しか渡されなかった場合でも所属事象を自動で引き当てる
        if uniq_articles:
            extra_items: set[str] = set(uniq_items)
            for i in range(0, len(uniq_articles), _CHUNK):
                chunk = uniq_articles[i : i + _CHUNK]
                marks = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    "SELECT DISTINCT item_id FROM event_item_members "  # noqa: S608
                    f"WHERE article_id IN ({marks})",
                    tuple(chunk),
                ).fetchall()
                for r in rows:
                    extra_items.add(str(r["item_id"]))
            uniq_items = sorted(extra_items)

        # 対象事象に属する記事も situation_evidence 再評価対象へ含める
        if uniq_items:
            all_arts: set[str] = set(uniq_articles)
            for i in range(0, len(uniq_items), _CHUNK):
                chunk = uniq_items[i : i + _CHUNK]
                marks = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    "SELECT DISTINCT article_id FROM event_item_members "  # noqa: S608
                    f"WHERE item_id IN ({marks})",
                    tuple(chunk),
                ).fetchall()
                for r in rows:
                    all_arts.add(str(r["article_id"]))
            uniq_articles = sorted(all_arts)

        # 1. event_item_versions.invalidated_at を設定 + event_items.current_version = 0
        for i in range(0, len(uniq_items), _CHUNK):
            chunk = uniq_items[i : i + _CHUNK]
            marks = ",".join("?" for _ in chunk)
            cur_v = conn.execute(
                "UPDATE event_item_versions SET invalidated_at = ? "  # noqa: S608
                f"WHERE item_id IN ({marks}) AND invalidated_at IS NULL",
                (at, *chunk),
            )
            invalidated_versions += int(cur_v.rowcount or 0)
            cur_i = conn.execute(
                "UPDATE event_items SET current_version = 0, updated_at = ? "  # noqa: S608
                f"WHERE id IN ({marks}) AND current_version != 0",
                (at, *chunk),
            )
            reset_event_items += int(cur_i.rowcount or 0)

        # 2. situation_evidence.assessed_at = NULL (再評価待ちへ戻す)
        for i in range(0, len(uniq_articles), _CHUNK):
            chunk = uniq_articles[i : i + _CHUNK]
            marks = ",".join("?" for _ in chunk)
            cur_e = conn.execute(
                "UPDATE situation_evidence SET assessed_at = NULL "  # noqa: S608
                f"WHERE article_id IN ({marks}) AND assessed_at IS NOT NULL",
                tuple(chunk),
            )
            reset_evidence_rows += int(cur_e.rowcount or 0)

    _log.info(
        "correction_propagated",
        reason=reason,
        items=len(uniq_items),
        articles=len(uniq_articles),
        invalidated_versions=invalidated_versions,
        reset_event_items=reset_event_items,
        reset_evidence_rows=reset_evidence_rows,
    )
    return CorrectionPropagationResult(
        invalidated_versions=invalidated_versions,
        reset_event_items=reset_event_items,
        reset_evidence_rows=reset_evidence_rows,
        reason=reason,
    )


__all__ = ["CorrectionPropagationResult", "propagate_event_correction"]
