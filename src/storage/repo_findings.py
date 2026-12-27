"""健全性の所見 (health_findings テーブル) のリポジトリ Mixin (M3)。"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from src.logging_config import mask_text
from src.ops.findings import Finding, FindingRecord, Severity
from src.storage.repo_base import RunHistoryRepositoryBase
from src.storage.row_mappers import _from_iso, _to_iso


def _mask_detail(detail: Mapping[str, str | int | float]) -> dict[str, str | int | float]:
    out: dict[str, str | int | float] = {}
    for k, v in detail.items():
        key = str(k)
        if isinstance(v, str):
            out[key] = mask_text(v)[:300]
        else:
            out[key] = v
    return out


def _row_to_finding(row: Any) -> FindingRecord:
    raw_detail = str(row["detail_json"] or "{}")
    try:
        parsed = json.loads(raw_detail)
        detail: dict[str, str | int | float] = (
            {
                str(k): v
                for k, v in parsed.items()
                if isinstance(v, (str, int, float)) and not isinstance(v, bool)
            }
            if isinstance(parsed, dict)
            else {}
        )
    except ValueError:
        detail = {}
    sev_raw = str(row["severity"] or "info")
    severity: Severity = cast(
        Severity, sev_raw if sev_raw in ("info", "warn", "critical") else "info"
    )
    first_seen = _from_iso(row["first_seen"]) or datetime.now(UTC)
    last_seen = _from_iso(row["last_seen"]) or first_seen
    return FindingRecord(
        key=str(row["key"]),
        monitor=str(row["monitor"]),
        severity=severity,
        title=str(row["title"]),
        detail=detail,
        first_seen=first_seen,
        last_seen=last_seen,
        resolved_at=_from_iso(row["resolved_at"]) if row["resolved_at"] else None,
        resolved_by=str(row["resolved_by"] or ""),
        ack_until=_from_iso(row["ack_until"]) if row["ack_until"] else None,
        ack_note=str(row["ack_note"] or ""),
        reopen_count=int(row["reopen_count"] or 0),
        last_escalated_at=(
            _from_iso(row["last_escalated_at"]) if row["last_escalated_at"] else None
        ),
    )


class FindingsMixin(RunHistoryRepositoryBase):
    """health_findings テーブルの読み書き (M3)。"""

    def upsert_finding(
        self,
        *,
        monitor: str,
        finding: Finding,
        now: datetime | None = None,
    ) -> tuple[FindingRecord, bool]:
        """所見を upsert し、(永続化後のレコード, 新規または再発か) を返す。"""
        ts_dt = now or datetime.now(UTC)
        ts = _to_iso(ts_dt)
        title = mask_text(finding.title)[:300]
        detail_masked = _mask_detail(finding.detail)
        detail_json = json.dumps(detail_masked, ensure_ascii=False, sort_keys=True)
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT key, monitor, severity, title, detail_json, first_seen, last_seen,"
                " resolved_at, resolved_by, ack_until, ack_note, reopen_count, last_escalated_at"
                " FROM health_findings WHERE key = ?",
                (finding.key,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO health_findings"
                    " (key, monitor, severity, title, detail_json, first_seen, last_seen,"
                    "  resolved_at, resolved_by, ack_until, ack_note, reopen_count,"
                    "  last_escalated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, NULL, '', NULL, '', 0, NULL)",
                    (finding.key, monitor, finding.severity, title, detail_json, ts, ts),
                )
                is_new = True
            elif existing["resolved_at"] is not None:
                # 解消済みの key が再発: first_seen を更新し reopen_count を増やす
                conn.execute(
                    "UPDATE health_findings"
                    " SET monitor = ?, severity = ?, title = ?, detail_json = ?,"
                    "     first_seen = ?, last_seen = ?, resolved_at = NULL, resolved_by = '',"
                    "     reopen_count = reopen_count + 1, last_escalated_at = NULL"
                    " WHERE key = ?",
                    (monitor, finding.severity, title, detail_json, ts, ts, finding.key),
                )
                is_new = True
            else:
                # 継続中: first_seen・ack・reopen_count・last_escalated_at を維持
                conn.execute(
                    "UPDATE health_findings"
                    " SET monitor = ?, severity = ?, title = ?, detail_json = ?, last_seen = ?"
                    " WHERE key = ?",
                    (monitor, finding.severity, title, detail_json, ts, finding.key),
                )
                is_new = False
            row = conn.execute(
                "SELECT key, monitor, severity, title, detail_json, first_seen, last_seen,"
                " resolved_at, resolved_by, ack_until, ack_note, reopen_count, last_escalated_at"
                " FROM health_findings WHERE key = ?",
                (finding.key,),
            ).fetchone()
        assert row is not None
        return _row_to_finding(row), is_new

    def resolve_missing_findings(
        self,
        *,
        monitor: str,
        active_keys: set[str],
        now: datetime | None = None,
    ) -> list[FindingRecord]:
        """指定 monitor の未解消行のうち今回返らなかった key を自動解消する。"""
        ts_dt = now or datetime.now(UTC)
        ts = _to_iso(ts_dt)
        resolved: list[FindingRecord] = []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT key, monitor, severity, title, detail_json, first_seen, last_seen,"
                " resolved_at, resolved_by, ack_until, ack_note, reopen_count, last_escalated_at"
                " FROM health_findings WHERE monitor = ? AND resolved_at IS NULL",
                (monitor,),
            ).fetchall()
            to_close = [str(r["key"]) for r in rows if str(r["key"]) not in active_keys]
            for key in to_close:
                conn.execute(
                    "UPDATE health_findings SET resolved_at = ?, resolved_by = 'auto'"
                    " WHERE key = ?",
                    (ts, key),
                )
                updated = conn.execute(
                    "SELECT key, monitor, severity, title, detail_json, first_seen, last_seen,"
                    " resolved_at, resolved_by, ack_until, ack_note, reopen_count,"
                    " last_escalated_at"
                    " FROM health_findings WHERE key = ?",
                    (key,),
                ).fetchone()
                if updated is not None:
                    resolved.append(_row_to_finding(updated))
        return resolved

    def list_findings(
        self,
        *,
        state: Literal["open", "resolved", "all"] = "open",
        monitor: str | None = None,
    ) -> list[FindingRecord]:
        """所見一覧を返す (state=open|resolved|all)。"""
        clauses: list[str] = []
        params: list[Any] = []
        if state == "open":
            clauses.append("resolved_at IS NULL")
        elif state == "resolved":
            clauses.append("resolved_at IS NOT NULL")
        if monitor is not None:
            clauses.append("monitor = ?")
            params.append(monitor)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT key, monitor, severity, title, detail_json, first_seen, last_seen,"
            " resolved_at, resolved_by, ack_until, ack_note, reopen_count, last_escalated_at"
            f" FROM health_findings{where}"
            " ORDER BY first_seen ASC, key ASC"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [_row_to_finding(r) for r in rows]

    def get_finding(self, key: str) -> FindingRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT key, monitor, severity, title, detail_json, first_seen, last_seen,"
                " resolved_at, resolved_by, ack_until, ack_note, reopen_count, last_escalated_at"
                " FROM health_findings WHERE key = ?",
                (key,),
            ).fetchone()
        return _row_to_finding(row) if row is not None else None

    def ack_finding(self, key: str, *, until: datetime, note: str = "") -> bool:
        """所見を期限付きで確認済み (ack) にする。行が存在しなければ False。"""
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE health_findings SET ack_until = ?, ack_note = ? WHERE key = ?",
                (_to_iso(until), mask_text(note)[:300], key),
            )
            return int(cur.rowcount or 0) > 0

    def resolve_finding_manual(self, key: str, *, now: datetime | None = None) -> bool:
        """所見を手動で閉じる (次の実行で条件が続いていれば再開する)。"""
        ts = _to_iso(now or datetime.now(UTC))
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE health_findings SET resolved_at = ?, resolved_by = 'manual'"
                " WHERE key = ? AND resolved_at IS NULL",
                (ts, key),
            )
            return int(cur.rowcount or 0) > 0

    def mark_findings_escalated(self, keys: Sequence[str], *, now: datetime | None = None) -> None:
        """7 日超の段上げ通知を送った所見の last_escalated_at を更新する。"""
        if not keys:
            return
        ts = _to_iso(now or datetime.now(UTC))
        with self._connect() as conn:
            for key in keys:
                conn.execute(
                    "UPDATE health_findings SET last_escalated_at = ? WHERE key = ?",
                    (ts, key),
                )

    def purge_old_resolved_findings(self, days: int = 90, *, now: datetime | None = None) -> int:
        """解消から N 日を超えた所見行を削除する (daily-maintenance 用)。"""
        cutoff = _to_iso((now or datetime.now(UTC)) - timedelta(days=days))
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM health_findings WHERE resolved_at IS NOT NULL AND resolved_at < ?",
                (cutoff,),
            )
            return int(cur.rowcount or 0)
