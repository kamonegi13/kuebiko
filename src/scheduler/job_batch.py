"""ジョブの一括 ON/OFF 更新 (Phase 0-06)。

``job_registry.py`` の肥大化を抑えるため、batch 更新ロジックを独立モジュールへ分離。
複数ジョブの ``enabled`` を 1 回の ``save_jobs`` (``app_config_versions`` 1 版のみ) で原子保存する。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from src.scheduler.job_registry import JobDef, load_jobs, save_jobs


def batch_set_jobs_enabled(
    updates: Mapping[str, bool],
    *,
    note: str = "batch toggle",
    db_path: Path | None = None,
) -> list[JobDef]:
    """複数ジョブの enabled を 1 回の版保存で一括更新する。

    存在しない job_id が含まれていれば ``KeyError`` を送出する (部分書込を防ぐ)。
    """
    if not updates:
        return []
    jobs = load_jobs(db_path=db_path)
    known = {j.id for j in jobs}
    missing = [jid for jid in updates if jid not in known]
    if missing:
        raise KeyError(missing[0])
    changed: list[JobDef] = []
    new_jobs: list[JobDef] = []
    for j in jobs:
        if j.id in updates:
            upd = j.model_copy(update={"enabled": bool(updates[j.id])})
            changed.append(upd)
            new_jobs.append(upd)
        else:
            new_jobs.append(j)
    save_jobs(new_jobs, note=note or "batch toggle", db_path=db_path)
    return changed
