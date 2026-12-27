"""DB 消失の番人 (src/storage/seed_guard.py / FL-12) の単体テスト。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from src.storage.config_store import save_config
from src.storage.seed_guard import MARKER, config_was_lost, write_marker


def test_lost_when_marker_and_no_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CONFIG_SEED_ALLOW_EMPTY", raising=False)
    marker = tmp_path / MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text('{"created_at": "2026-12-28"}\n', encoding="utf-8")
    db_path = tmp_path / "data" / "run_history.db"

    assert config_was_lost(tmp_path, db_path=db_path) is True

    save_config("routing_rules", {"version": 2, "rules": []}, db_path=db_path)
    assert config_was_lost(tmp_path, db_path=db_path) is False


def test_fresh_install_without_marker_seeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CONFIG_SEED_ALLOW_EMPTY", raising=False)
    db_path = tmp_path / "data" / "run_history.db"

    assert config_was_lost(tmp_path, db_path=db_path) is False
    # config がまだ空の間は marker を書かない
    write_marker(tmp_path, db_path=db_path)
    assert not (tmp_path / MARKER).exists()

    # seed で行が入ったら marker が atomic に書かれる
    db_path.parent.mkdir(parents=True, exist_ok=True)
    save_config("routing_rules", {"version": 2, "rules": []}, db_path=db_path)
    write_marker(tmp_path, db_path=db_path)
    marker = tmp_path / MARKER
    assert marker.exists()
    data = json.loads(marker.read_text(encoding="utf-8"))
    assert "created_at" in data


def test_allow_empty_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = tmp_path / MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text('{"created_at": "2026-12-28"}\n', encoding="utf-8")
    db_path = tmp_path / "data" / "run_history.db"

    monkeypatch.setenv("CONFIG_SEED_ALLOW_EMPTY", "1")
    assert config_was_lost(tmp_path, db_path=db_path) is False


def test_main_exits_2_when_config_lost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from src import main as main_mod

    marker = tmp_path / MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text('{"created_at": "2026-12-28"}\n', encoding="utf-8")
    monkeypatch.setenv("CTI_PROJECT_ROOT", str(tmp_path))
    monkeypatch.delenv("CONFIG_SEED_ALLOW_EMPTY", raising=False)
    run_mock = AsyncMock()
    monkeypatch.setattr(main_mod, "run_default", run_mock)

    rc = main_mod.main(["--dry-run"])
    assert rc == 2
    assert run_mock.call_count == 0
    assert "config database appears lost" in capsys.readouterr().err
