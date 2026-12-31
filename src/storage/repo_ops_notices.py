"""ops 通知の永続化 (ops_notices テーブル、run_history 分割の一部)。

``src.ui.services.ops_notify.post_ops_message`` が Discord ops webhook へ送る通知を
DB にも残す。webhook 不達・未設定・送信例外でも必ず 1 行残ることで、access_audit
(2026-08-02) と同型の教訓「stdout は監査にならない」「成功も記録しないと沈黙の意味を
決められない」をこの通知経路にも適用する。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from src.logging_config import mask_text
from src.storage.repo_base import RunHistoryRepositoryBase
from src.storage.row_mappers import _to_iso


class OpsNoticesMixin(RunHistoryRepositoryBase):
    """ops_notices テーブルの読み書き。"""

    def record_ops_notice(
        self,
        *,
        title: str,
        body: str,
        importance: str = "low",
        sent: bool,
        when: datetime | None = None,
    ) -> None:
        """ops 通知を 1 行追記する (append-only)。

        呼び出し側 (ops_notify._persist_ops_notice) は失敗を握って warning に落とす —
        監査の書き込み失敗で通知そのものの送信を止めない (access_audit と同じ方針)。
        """
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO ops_notices (created_at, title, body, importance, sent)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    _to_iso(when or datetime.now(UTC)),
                    mask_text(title)[:200],
                    mask_text(body)[:4000],
                    importance,
                    1 if sent else 0,
                ),
            )

    def list_ops_notices(self, limit: int = 50) -> list[dict[str, Any]]:
        """ops 通知を新しい順に返す (運用画面「履歴・監査」タブ用)。"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, created_at, title, body, importance, sent, attempts, expired_at"
                " FROM ops_notices ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "created_at": str(r["created_at"]),
                "title": str(r["title"]),
                "body": str(r["body"]),
                "importance": str(r["importance"]),
                "sent": bool(r["sent"]),
                "attempts": int(r["attempts"]),
                "expired_at": str(r["expired_at"]) if r["expired_at"] is not None else None,
            }
            for r in rows
        ]

    def list_unsent_ops_notices(self, since: datetime, limit: int = 20) -> list[dict[str, Any]]:
        """再送対象の未送信 ops 通知を古い順に返す (JB-16)。

        直近 ``since`` 以降・importance が high/medium・試行回数 5 未満が対象。
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, created_at, title, body, importance, sent, attempts"
                " FROM ops_notices"
                " WHERE sent = 0"
                "   AND COALESCE(expired_at, '') = ''"
                "   AND importance IN ('high', 'medium')"
                "   AND attempts < 5"
                "   AND created_at >= ?"
                " ORDER BY created_at ASC, id ASC"
                " LIMIT ?",
                (_to_iso(since), int(limit)),
            ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "created_at": str(r["created_at"]),
                "title": str(r["title"]),
                "body": str(r["body"]),
                "importance": str(r["importance"]),
                "sent": bool(r["sent"]),
                "attempts": int(r["attempts"]),
            }
            for r in rows
        ]

    def mark_ops_notice_retry(self, notice_id: int, *, sent: bool) -> None:
        """再送の試行回数を 1 増やし、成功時は sent=1 に更新する (JB-16)。"""
        with self._connect() as conn:
            conn.execute(
                "UPDATE ops_notices"
                " SET attempts = attempts + 1,"
                "     sent = CASE WHEN ? = 1 THEN 1 ELSE sent END"
                " WHERE id = ?",
                (1 if sent else 0, int(notice_id)),
            )

    def expire_stale_ops_notices(
        self,
        *,
        now: datetime | None = None,
        max_age_days: int = 30,
        max_attempts: int = 5,
    ) -> int:
        """再送不能となった未送信 ops 通知へ expired_at を付与して退避する (Step A1 / H4)。"""
        from datetime import timedelta

        ref = now or datetime.now(UTC)
        cutoff = _to_iso(ref - timedelta(days=max_age_days))
        now_iso = _to_iso(ref)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE ops_notices"
                " SET expired_at = ?"
                " WHERE sent = 0"
                "   AND COALESCE(expired_at, '') = ''"
                "   AND (attempts >= ? OR created_at < ?)",
                (now_iso, int(max_attempts), cutoff),
            )
            return int(cur.rowcount or 0)
