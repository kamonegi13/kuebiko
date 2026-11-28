"""状況総括の「総括」の入力のうち DB を読む部分 (前の期間の写し・常設の問い)。読み取りだけ。

前の期間は ``status_synthesis`` に保存した estimate (``tradecraft.grounded_estimate``) を
読み戻し、その期間の窓で判定の属性を引き直して、今期と同じ関数 (``overall_inputs.snapshot``) で
写しを作る。
保存済みの estimate が正 (記録の時点の判定) なので、件数は再現できる。設計
docs/synthesis_overall_assessment.md §3.1。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Protocol

from src.logging_config import get_logger
from src.storage.records import StatusSynthesisRecord
from src.storage.repo_judgment_attrs import JudgmentAttrs
from src.synthesis.grounded.estimate import estimate_from_dict
from src.synthesis.grounded.overall_inputs import (
    DEFAULT_HISTORY_WINDOWS,
    HISTORY_WINDOWS,
    StandingMove,
    WindowSnapshot,
    snapshot,
    standing_moves,
)

_log = get_logger(__name__)


class _Repo(Protocol):
    def list_synthesis(
        self, *, period_type: str, limit: int = ...
    ) -> list[StatusSynthesisRecord]: ...

    def get_judgment_attrs(
        self, situation_ids: Sequence[str], *, since: datetime, until: datetime
    ) -> dict[str, JudgmentAttrs]: ...


def _estimate_of(record: StatusSynthesisRecord) -> Any:
    data = json.loads(record.tradecraft or "{}").get("grounded_estimate")
    return estimate_from_dict(data) if isinstance(data, dict) else None


def load_history(
    repo: _Repo, *, period_type: str, before: datetime, windows: int | None = None
) -> tuple[WindowSnapshot, ...]:
    """``before`` より前に始まる期間の写し (新しい順、最大 ``windows`` 件)。

    読めない記録は飛ばす。
    """
    n = windows or HISTORY_WINDOWS.get(period_type, DEFAULT_HISTORY_WINDOWS)
    out: list[WindowSnapshot] = []
    for record in repo.list_synthesis(period_type=period_type, limit=n + 3):
        if record.period_start >= before or len(out) >= n:
            continue
        try:
            est = _estimate_of(record)
            if est is None:
                continue
            attrs = repo.get_judgment_attrs(
                [j.id for j in est.judgments], since=est.period_start, until=est.period_end
            )
            out.append(
                snapshot(
                    est.judgments, attrs, period_start=est.period_start, period_end=est.period_end
                )
            )
        except Exception as e:  # noqa: BLE001 — 1 期間が読めなくても総括は止めない
            _log.warning("synthesis_overall_history_failed", error_type=type(e).__name__)
    return tuple(out)


def load_standing(
    *, period_start: datetime, period_end: datetime, period_type: str
) -> tuple[tuple[StandingMove, ...], int]:
    """常設の問いの答えの動き (期間の終わり時点)。日次は直近 24 時間、それ以外は期間の窓。"""
    from src.ui.services.standing_posture import build_standing_posture

    since = period_end - timedelta(hours=24) if period_type == "daily" else period_start
    cards = build_standing_posture(now=period_end)
    return standing_moves(cards, since=since, until=period_end)


__all__ = ["load_history", "load_standing"]
