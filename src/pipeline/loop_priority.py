"""救済の後段化の **shadow** (2026-11-28、D4 の O2)。

**配信を変えない記録だけ**。適用 (``=1``) は測定計画 (pipeline_improvements_2026_11_20 の
PLAN.md step 9) の後なので未実装で、``1`` を渡しても shadow に倒す。

- ``GEO_RESCUE_DEFER=0|shadow``: 救済 (D4 O2) を後段へ回したら空く時間と枠の見積りを
  ログ ``geo_rescue_defer_shadow`` (救済の秒数・救済した件数・うちループの枠に入った件数) に出す。
"""

from __future__ import annotations

import os
from typing import Literal

from src.logging_config import get_logger

_log = get_logger(__name__)

DEFER_FLAG = "GEO_RESCUE_DEFER"

Mode = Literal["off", "shadow"]


def _to_mode(raw: str) -> Mode:
    # 1 / on も shadow に倒す (適用は未実装 — 配信の順は変えない)
    return "shadow" if raw.strip().lower() in {"shadow", "1", "on"} else "off"


def defer_mode() -> Mode:
    return _to_mode(os.environ.get(DEFER_FLAG, "0"))


def log_defer_shadow(
    *, rescue_seconds: float, rescued: int, rescued_in_kept: int, kept: int
) -> None:
    """救済を後段へ回したときに空く時間と枠の見積り。"""
    _log.info(
        "geo_rescue_defer_shadow",
        rescue_seconds=round(rescue_seconds, 1),
        rescued=rescued,
        rescued_in_kept=rescued_in_kept,
        kept=kept,
    )
