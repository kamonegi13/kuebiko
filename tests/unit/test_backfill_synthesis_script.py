"""訂正 3: scripts/backfill_weekly_synthesis.py の CLI 引数テスト。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any


def _load_script() -> Any:
    path = Path(__file__).resolve().parents[2] / "scripts" / "backfill_weekly_synthesis.py"
    spec = importlib.util.spec_from_file_location("backfill_weekly_synthesis", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_daily_period_is_accepted() -> None:
    mod = _load_script()
    args = mod._build_parser().parse_args(  # noqa: SLF001
        ["--period", "daily", "--as-of", "2026-12-25T22:12:01+00:00", "--dry-run"]
    )
    assert args.period == "daily"
    assert args.as_of == "2026-12-25T22:12:01+00:00"
    assert args.dry_run is True
