"""期限付き保守停止の印 (data/maintenance_pause.json) の読み取り (JB-01 / M4)。

印の書式は host M4 と共通:
``{"version":1,"mode":"jobs"|"container","since_epoch":0,"until_epoch":0,"reason":"","token":"","stopped_jobs":[]}``

アプリが読むのは ``since_epoch``・``until_epoch``・``reason``。
ファイルが無い・壊れている・期限切れは ``None`` (壊れは warning ログ)。
``until_epoch - since_epoch`` が 14400 秒 (4 時間) を超える分は ``since_epoch + 14400`` に切る。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from src.logging_config import get_logger

_log = get_logger(__name__)

MAX_PAUSE_SECONDS: Final[int] = 14400
DEFAULT_PAUSE_PATH: Final[Path] = Path("data/maintenance_pause.json")

#: 保守停止中でも止めない監視ジョブ (JB-01)
PAUSE_EXEMPT_JOBS: Final[frozenset[str]] = frozenset({"daily-heartbeat", "public-reachability"})


@dataclass(frozen=True)
class PauseInfo:
    """有効な保守停止の情報。"""

    until: datetime
    reason: str


def active_pause(
    now: datetime | None = None,
    path: Path | None = None,
) -> PauseInfo | None:
    """期限内の保守停止があれば ``PauseInfo``、無ければ ``None`` を返す。"""
    target = DEFAULT_PAUSE_PATH if path is None else path
    if not target.is_file():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("pause marker must be a JSON object")
        since_epoch = int(raw["since_epoch"])
        until_epoch = int(raw["until_epoch"])
        reason = str(raw.get("reason", ""))
    except Exception as exc:  # noqa: BLE001 — 壊れた印は None 扱い (起動・実行を落とさない)
        _log.warning("maintenance_pause_unreadable", path=str(target), error=type(exc).__name__)
        return None

    capped_until_epoch = min(until_epoch, since_epoch + MAX_PAUSE_SECONDS)
    now_dt = datetime.now(UTC) if now is None else now.astimezone(UTC)
    until_dt = datetime.fromtimestamp(capped_until_epoch, tz=UTC)
    if now_dt >= until_dt:
        return None
    return PauseInfo(until=until_dt, reason=reason)
