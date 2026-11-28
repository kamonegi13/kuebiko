"""意味の関門の判定の記録 (``semantic_gate_decisions``、2026-11-28)。

同じ対象 (記事・改訂) の判定を 1 度だけ計算し、消費者が使い回すための表。本文は持たない
(確率・ラベル・比べた辞書の判定のみ)。読み書きの失敗は握って「記録なし」に倒す (判定を止めない)。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from src.logging_config import get_logger
from src.semantic_gates.spec import GateDecision

_log = get_logger(__name__)

RETENTION_DAYS = 180
_COLUMNS = (
    "gate, subject_id, input_sha, model, probe_format, question_version,"
    " probs_json, label, calibrated, baseline, decided_at"
)


class _Repo(Protocol):
    def _connect(self) -> Any: ...


def _row_to_decision(row: Any) -> GateDecision:
    return GateDecision(
        gate=str(row["gate"]),
        subject_id=str(row["subject_id"]),
        label=str(row["label"]),
        probs={str(k): float(v) for k, v in json.loads(row["probs_json"]).items()},
        calibrated=bool(row["calibrated"]),
        model=str(row["model"]),
        probe_format=str(row["probe_format"]),
        question_version=str(row["question_version"]),
        baseline=None if row["baseline"] is None else str(row["baseline"]),
        cached=True,
    )


class DecisionStore:
    """``semantic_gate_decisions`` の読み書き。"""

    def __init__(self, repo: _Repo, *, now: datetime | None = None) -> None:
        self._repo = repo
        self._now = now or datetime.now(UTC)

    def get(
        self, gate: str, subject_id: str, isha: str, model: str, fmt: str, version: str
    ) -> GateDecision | None:
        try:
            with self._repo._connect() as conn:  # noqa: SLF001
                row = conn.execute(
                    f"SELECT {_COLUMNS} FROM semantic_gate_decisions"  # noqa: S608 — 列名は定数
                    " WHERE gate = ? AND subject_id = ? AND input_sha = ? AND model = ?"
                    " AND probe_format = ? AND question_version = ?",
                    (gate, subject_id, isha, model, fmt, version),
                ).fetchone()
        except Exception as e:  # noqa: BLE001
            _log.warning("semantic_gate_read_failed", gate=gate, error_type=type(e).__name__)
            return None
        return None if row is None else _row_to_decision(row)

    def latest(
        self, gate: str, subject_ids: Sequence[str], model: str, fmt: str, version: str
    ) -> dict[str, GateDecision]:
        """対象ごとの最新の判定 (入力の sha は問わない = 消費者の使い回し用)。"""
        if not subject_ids:
            return {}
        marks = ",".join("?" for _ in subject_ids)
        try:
            with self._repo._connect() as conn:  # noqa: SLF001
                rows = conn.execute(
                    f"SELECT {_COLUMNS} FROM semantic_gate_decisions"  # noqa: S608 — 列名は定数
                    f" WHERE gate = ? AND model = ? AND probe_format = ?"
                    f" AND question_version = ? AND subject_id IN ({marks})"
                    " ORDER BY decided_at",
                    (gate, model, fmt, version, *subject_ids),
                ).fetchall()
        except Exception as e:  # noqa: BLE001
            _log.warning("semantic_gate_read_failed", gate=gate, error_type=type(e).__name__)
            return {}
        return {str(r["subject_id"]): _row_to_decision(r) for r in rows}

    def put(self, decision: GateDecision, isha: str) -> None:
        values = (
            decision.gate,
            decision.subject_id,
            isha,
            decision.model,
            decision.probe_format,
            decision.question_version,
            json.dumps(dict(decision.probs), ensure_ascii=False, sort_keys=True),
            decision.label,
            int(decision.calibrated),
            decision.baseline,
            self._now.isoformat(),
        )
        try:
            with self._repo._connect() as conn:  # noqa: SLF001
                conn.execute(
                    f"INSERT INTO semantic_gate_decisions ({_COLUMNS})"  # noqa: S608 — 列名は定数
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(gate, subject_id, input_sha, model, probe_format,"
                    " question_version)"
                    " DO UPDATE SET probs_json = excluded.probs_json, label = excluded.label,"
                    " calibrated = excluded.calibrated, baseline = excluded.baseline,"
                    " decided_at = excluded.decided_at",
                    values,
                )
        except Exception as e:  # noqa: BLE001
            _log.warning(
                "semantic_gate_write_failed", gate=decision.gate, error_type=type(e).__name__
            )

    def purge(self, days: int = RETENTION_DAYS) -> None:
        cutoff = (self._now - timedelta(days=days)).isoformat()
        try:
            with self._repo._connect() as conn:  # noqa: SLF001
                conn.execute("DELETE FROM semantic_gate_decisions WHERE decided_at < ?", (cutoff,))
        except Exception as e:  # noqa: BLE001
            _log.warning("semantic_gate_purge_failed", error_type=type(e).__name__)


__all__ = ["RETENTION_DAYS", "DecisionStore"]
