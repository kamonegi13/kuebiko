"""DB 設定と seed YAML の差分を監視する M3 monitor (FL-12 / W-2-1-12)。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository
from src.storage.seed_export import compare_db_and_seeds
from src.tools import env


def _resolve_project_root() -> Path:
    root_env = env.flag("CTI_PROJECT_ROOT", "")
    if root_env:
        return Path(root_env)
    return Path(__file__).resolve().parents[3]


def check_config_seeds(
    repo: RunHistoryRepository,
    now: datetime,
    *,
    project_root: Path | None = None,
) -> list[Finding]:
    """DB の現行設定と seed YAML に差があれば ``config.seed_stale`` (info) を返す。"""
    _ = now
    root = project_root or _resolve_project_root()
    diffs = compare_db_and_seeds(root, db_path=repo.db_path)
    stale = [d for d in diffs if d.status in ("diff", "missing_seed")]
    if not stale:
        return []
    total_diffs = sum(d.diff_count for d in stale)
    key_summary = ", ".join(f"{d.key}({d.diff_count})" for d in stale)
    return [
        Finding(
            key="config.seed_stale",
            severity="info",
            title=f"DB の設定と seed YAML に差分あり ({len(stale)} 件)",
            detail={
                "stale_keys": len(stale),
                "total_diffs": total_diffs,
                "keys": key_summary,
            },
        )
    ]
