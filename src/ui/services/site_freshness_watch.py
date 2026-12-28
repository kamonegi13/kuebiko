"""公開面の書き出し・配信の鮮度の見張り (2026-11-28 / HO-12・JB-21)。

標準面 (公開サイト) とアドバンスド面の ``meta.json`` (書き出し鮮度) に加え、
面ごとの配信成功印 ``deploy_site_last_ok.<side>.json`` (配信鮮度) を監視する。
移行中に面ごとの印が無い (単一 ``deploy_site_last_ok.json`` のみ) 場合は None とみなす。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from src.logging_config import get_logger
from src.ops.findings import Finding

_log = get_logger(__name__)

STALE_HOURS = 3
STAMP_STALE_HOURS: dict[str, int] = {"public": 3, "mirror": 7}
DEFAULT_DATA_DIR = Path("/app/data")
_SITES: tuple[tuple[str, str], ...] = (
    ("標準", "public_site_dist/data/meta.json"),
    ("アドバンスド", "mirror_dist/data/meta.json"),
)


def _age_hours(meta_path: Path, now: datetime) -> float | None:
    """meta の generated_at からの経過時間。読めなければ None。"""
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))["generated_at"]
        at = datetime.fromisoformat(str(raw))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    at = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
    return (now - at).total_seconds() / 3600


def stamp_age_hours(data_dir: Path, side: str, now: datetime) -> float | None:
    """面ごとの配信成功印 ``deploy_site_last_ok.<side>.json`` の経過時間。

    単一の ``deploy_site_last_ok.json`` しかない移行中は None を返す (HO-12)。
    """
    path = data_dir / f"deploy_site_last_ok.{side}.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(raw, dict):
        return None
    ep = raw.get("ts_epoch") or raw.get("epoch")
    if isinstance(ep, (int, float)) and ep > 0:
        return (now.timestamp() - float(ep)) / 3600
    ts_str = raw.get("ts") or raw.get("finished_at") or raw.get("generated_at")
    if ts_str:
        try:
            at = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
        except ValueError:
            return None
        at = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
        return (now - at).total_seconds() / 3600
    return None


def check_deploy_stale(
    data_dir: Path = DEFAULT_DATA_DIR, now: datetime | None = None
) -> list[Finding]:
    """面ごとの配信印の鮮度超過を M3 所見 ``site.deploy_stale:<side>`` で返す (HO-12)。"""
    at = now or datetime.now(UTC)
    findings: list[Finding] = []
    for side, limit in STAMP_STALE_HOURS.items():
        age = stamp_age_hours(data_dir, side, at)
        if age is not None and age > limit:
            findings.append(
                Finding(
                    key=f"site.deploy_stale:{side}",
                    severity="warn",
                    title=f"公開面配信の最終成功が古い ({side}): {age:.1f}h 前 (上限 {limit}h)",
                    detail={"side": side, "age_hours": round(age, 1), "limit_hours": limit},
                )
            )
    return findings


def build_site_freshness_line(
    *, data_dir: Path = DEFAULT_DATA_DIR, now: datetime | None = None
) -> str | None:
    """ハートビートの 1 行。失敗は None (ハートビート本体は止めない)。"""
    try:
        at = now or datetime.now(UTC)
        parts: list[str] = []
        warned = False
        for label, rel in _SITES:
            age = _age_hours(data_dir / rel, at)
            if age is None:
                parts.append(f"{label} meta なし")
            elif age > STALE_HOURS:
                warned = True
                parts.append(f"{label} {age:.0f}h 前 ⚠️")
            else:
                parts.append(f"{label} {age:.0f}h 前")
        for side, limit in STAMP_STALE_HOURS.items():
            s_age = stamp_age_hours(data_dir, side, at)
            if s_age is None:
                continue
            if s_age > limit:
                warned = True
                parts.append(f"配信 {side} {s_age:.0f}h 前 ⚠️")
            else:
                parts.append(f"配信 {side} {s_age:.0f}h 前")
        prefix = "⚠️ 公開面の書き出し" if warned else "公開面の書き出し"
        return f"{prefix}: " + " / ".join(parts)
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を止めない
        _log.warning("site_freshness_line_failed", error_type=type(e).__name__)
        return None


__all__ = [
    "DEFAULT_DATA_DIR",
    "STALE_HOURS",
    "STAMP_STALE_HOURS",
    "build_site_freshness_line",
    "check_deploy_stale",
    "stamp_age_hours",
]
