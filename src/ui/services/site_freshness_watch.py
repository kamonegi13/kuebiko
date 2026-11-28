"""公開面の書き出しの鮮度の見張り (2026-11-28、11-28 監査 P0-1 の沈黙の検知)。

標準面 (公開サイト) の書き出しが約 45 時間止まっていたのに誰も気付かなかった (毎時の
LaunchAgent が毎回失敗し、公開面は 11-26 昼のままだった)。標準面と アドバンスド面の
``meta.json`` の ``generated_at`` が ``STALE_HOURS`` を超えて古ければ日次ハートビートに ⚠。

閾値 3 時間: 標準は毎時・アドバンスドは 3 時間ごとの配信 (§12) のうち遅い方に合わせる。
書き出しは dist の中で作り直すので、meta が一時的に無いことがある。無いときは ⚠ を付けず
「meta なし」とだけ出す (読めない ≠ 古い)。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from src.logging_config import get_logger

_log = get_logger(__name__)

STALE_HOURS = 3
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
        prefix = "⚠️ 公開面の書き出し" if warned else "公開面の書き出し"
        return f"{prefix}: " + " / ".join(parts)
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を止めない
        _log.warning("site_freshness_line_failed", error_type=type(e).__name__)
        return None


__all__ = ["STALE_HOURS", "build_site_freshness_line"]
