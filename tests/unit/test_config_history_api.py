"""config_history API のテスト (SF-27: job_schedules の履歴登録・検証・scheduler 再適用)。"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.scheduler.job_registry import JOBS_KEY, default_jobs, save_jobs
from src.storage import config_store
from src.storage.db_backend import connect as _real_connect
from src.ui.api import config_history as ch_mod


def _use_tmp_db(monkeypatch: pytest.MonkeyPatch, db: Path) -> None:
    monkeypatch.setattr(config_store, "_backend_connect", lambda _p=None: _real_connect(db))


_REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeScheduler:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.cron_updates: list[tuple[str, int, int]] = []
        self.interval_updates: list[tuple[str, int]] = []
        self.paused: list[str] = []

    def update_cron(
        self,
        hour: int,
        minute: int,
        *,
        job_id: str,
        day_of_week: str | None = None,
        day: str | None = None,
    ) -> None:
        if self.fail:
            raise RuntimeError("scheduler boom")
        self.cron_updates.append((job_id, hour, minute))

    def update_interval(
        self,
        interval_minutes: int,
        *,
        job_id: str,
        offset_minutes: int = 0,
    ) -> None:
        if self.fail:
            raise RuntimeError("scheduler boom")
        self.interval_updates.append((job_id, interval_minutes))

    def pause(self, *, job_id: str) -> None:
        if self.fail:
            raise RuntimeError("scheduler boom")
        self.paused.append(job_id)


def _make_client(scheduler: Any = None) -> TestClient:
    app = FastAPI()
    app.state.scheduler = scheduler
    app.include_router(ch_mod.config_history_api)
    return TestClient(app)


def test_job_schedules_revert_reapplies_scheduler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "test.db"
    _use_tmp_db(monkeypatch, db)

    jobs_v1 = default_jobs()
    v1 = save_jobs(jobs_v1, note="v1 seed", db_path=db)

    # morning-brief の時刻を変えた v2 を保存する
    jobs_v2 = [
        j.model_copy(update={"hour": 8, "minute": 15}) if j.id == "morning-brief" else j
        for j in jobs_v1
    ]
    save_jobs(jobs_v2, note="v2 shift", db_path=db)

    sched = _FakeScheduler()
    client = _make_client(scheduler=sched)

    # 一覧に job_schedules が載っている
    keys_res = client.get("/api/v1/config-history")
    assert keys_res.status_code == 200
    assert any(k["key"] == JOBS_KEY for k in keys_res.json()["keys"])

    # v1 へ戻すと scheduler に v1 の時刻が再適用される
    res = client.post(f"/api/v1/config-history/{JOBS_KEY}/revert", json={"version": v1})
    assert res.status_code == 200
    body = res.json()
    assert body["reverted"] is True
    assert body["applied"] is True
    orig_morning = next(j for j in jobs_v1 if j.id == "morning-brief")
    assert (
        "morning-brief",
        orig_morning.hour,
        orig_morning.minute or 0,
    ) in sched.cron_updates


def test_job_schedules_revert_rejects_invalid_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "test.db"
    _use_tmp_db(monkeypatch, db)

    bad_v = config_store.save_config(JOBS_KEY, [{"id": "broken"}], note="bad", db_path=db)
    client = _make_client(scheduler=_FakeScheduler())
    res = client.post(f"/api/v1/config-history/{JOBS_KEY}/revert", json={"version": bad_v})
    assert res.status_code == 400


def test_job_schedules_revert_reports_applied_false_on_scheduler_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "test.db"
    _use_tmp_db(monkeypatch, db)

    v1 = save_jobs(default_jobs(), note="v1 seed", db_path=db)
    monkeypatch.setattr(
        "src.scheduler.job_registry.apply_job_registry",
        lambda _s, _j: (_ for _ in ()).throw(RuntimeError("apply exploded")),
    )
    client = _make_client(scheduler=_FakeScheduler())
    res = client.post(f"/api/v1/config-history/{JOBS_KEY}/revert", json={"version": v1})
    assert res.status_code == 200
    assert res.json()["applied"] is False


# 動的に key を渡す汎用ヘルパ (自身や block prompt registry、source_store) は個別検証する。
_DYNAMIC_SAVE_CONFIG_CALLERS: dict[str, str] = {
    "src/storage/config_store.py": "seed_config_if_absent の汎用ラッパ",
    "src/ui/api/config_history.py": "revert_config 自身 (_require_known_key で検査済み)",
    "src/ui/api/prompt_blocks.py": "PromptSpec.config_key (_register_block_prompt_keys が全登録)",
    "src/prompts/v2_policy.py": (
        "EnvelopeSpec.policy_config_key (_register_block_prompt_keys が全登録)"
    ),
    "src/sources/source_store.py": "config_key_for(transport) (feeds/watchers/scrapers を登録済み)",
}


def _resolve_key_expr(node: ast.expr, tree: ast.Module, rel_path: str) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        mod_name = rel_path.removesuffix(".py").replace("/", ".")
        mod = importlib.import_module(mod_name)
        val = getattr(mod, node.id, None)
        if isinstance(val, str):
            return val
        for stmt in ast.walk(tree):
            if isinstance(stmt, ast.ImportFrom) and stmt.module:
                for alias in stmt.names:
                    local_name = alias.asname or alias.name
                    if local_name == node.id:
                        imported_mod = importlib.import_module(stmt.module)
                        imported_val = getattr(imported_mod, alias.name)
                        if isinstance(imported_val, str):
                            return imported_val
    raise AssertionError(f"save_config の key 引数を解決できません: {rel_path}: {ast.dump(node)}")


def test_every_config_key_is_registered() -> None:
    """src/ 内の全 save_config() 呼出先キーが config_history._KNOWN_KEYS に載っている。"""
    discovered: set[str] = set()
    for py_file in sorted((_REPO_ROOT / "src").rglob("*.py")):
        rel = py_file.relative_to(_REPO_ROOT).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            is_save = (isinstance(func, ast.Name) and func.id == "save_config") or (
                isinstance(func, ast.Attribute) and func.attr == "save_config"
            )
            if not is_save or not node.args:
                continue
            if rel in _DYNAMIC_SAVE_CONFIG_CALLERS:
                continue
            discovered.add(_resolve_key_expr(node.args[0], tree, rel))

    # 動的呼出元の全キーも展開して検査に含める
    from src.prompts.registry import all_specs

    discovered.update(spec.config_key for spec in all_specs())
    discovered.update({"feeds", "watchers", "scrapers"})

    missing = sorted(discovered - set(ch_mod._KNOWN_KEYS))
    assert not missing, f"_KNOWN_KEYS に未登録の config key があります: {missing}"
