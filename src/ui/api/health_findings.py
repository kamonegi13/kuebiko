"""健全性の所見 (health_findings) の一覧・確認済み・手動クローズ API (M3)。

匿名公開はしない (``read_only_policy.PUBLIC_GET_ALLOWLIST`` に入れない = Tier1 認証済みのみ)。
書き込み (ack / resolve) は ``write_policy.py`` で ``local_only`` (ローカル専用 Tier2)。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from src.ops.findings import SEVERITY_RANK, FindingRecord

health_findings_api = APIRouter(prefix="/api/v1", tags=["health-findings"])


class AckFindingBody(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    days: int = Field(default=7, ge=1, le=90)
    note: str = Field(default="", max_length=300)


class ResolveFindingBody(BaseModel):
    key: str = Field(min_length=1, max_length=200)


def _serialize_finding(rec: FindingRecord, now: datetime) -> dict[str, Any]:
    return {
        "key": rec.key,
        "monitor": rec.monitor,
        "severity": rec.severity,
        "title": rec.title,
        "detail": dict(rec.detail),
        "first_seen": rec.first_seen.isoformat(),
        "last_seen": rec.last_seen.isoformat(),
        "age_days": rec.age_days(now),
        "resolved_at": rec.resolved_at.isoformat() if rec.resolved_at else None,
        "ack_until": rec.ack_until.isoformat() if rec.ack_until else None,
        "ack_note": rec.ack_note,
        "reopen_count": rec.reopen_count,
    }


@health_findings_api.get("/health-findings")
def list_health_findings(
    request: Request,
    state: Literal["open", "resolved", "all"] = Query(default="open"),
) -> dict[str, Any]:
    """健全性の所見一覧を返す (state=open|resolved|all)。"""
    repo = request.app.state.repo
    now = datetime.now(UTC)
    records = repo.list_findings(state=state)
    ordered = sorted(
        records,
        key=lambda f: (
            0 if f.resolved_at is None else 1,
            SEVERITY_RANK.get(f.severity, 9),
            f.first_seen,
            f.key,
        ),
    )
    return {"items": [_serialize_finding(r, now) for r in ordered]}


@health_findings_api.post("/health-findings/ack")
def ack_health_finding(request: Request, body: AckFindingBody) -> dict[str, Any]:
    """所見を期限付きで確認済み (ack) にする (1〜90 日)。"""
    repo = request.app.state.repo
    key = body.key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="key は必須です")
    until = datetime.now(UTC) + timedelta(days=body.days)
    updated = repo.ack_finding(key, until=until, note=body.note.strip())
    if not updated:
        raise HTTPException(status_code=404, detail="対象の所見が見つかりません")
    return {"ok": True, "key": key, "ack_until": until.isoformat()}


@health_findings_api.post("/health-findings/resolve")
def resolve_health_finding(request: Request, body: ResolveFindingBody) -> dict[str, Any]:
    """所見を手動で閉じる (次の監視実行で条件が残っていれば再開する)。"""
    repo = request.app.state.repo
    key = body.key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="key は必須です")
    updated = repo.resolve_finding_manual(key)
    if not updated:
        raise HTTPException(status_code=404, detail="対象の未解消所見が見つかりません")
    return {"ok": True, "key": key}
