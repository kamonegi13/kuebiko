"""Step B2b (H10: kuebiko_ro 最小権限・DDL 42501 制御・restore_db 連携) の単体テスト。"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

from src.storage import config_store
from src.storage.run_history import RunHistoryRepository

REPO_ROOT = Path(__file__).resolve().parents[2]
ENSURE_RO_SCRIPT = REPO_ROOT / "scripts" / "ensure_ro_role.sh"
RESTORE_DB_SCRIPT = REPO_ROOT / "scripts" / "restore_db.sh"


class InsufficientPrivilege(Exception):  # noqa: N818 — psycopg の型名を模す
    sqlstate = "42501"


class TestConfigStore42501Guard:
    def test_42501_ignored_only_when_read_only_enabled(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        exc = InsufficientPrivilege("permission denied for schema public")
        monkeypatch.delenv("READ_ONLY", raising=False)
        assert config_store.is_read_only_error(exc) is False

        monkeypatch.setenv("READ_ONLY", "0")
        assert config_store.is_read_only_error(exc) is False

        monkeypatch.setenv("READ_ONLY", "1")
        assert config_store.is_read_only_error(exc) is True

    def test_repo_base_skips_ensure_pg_schema_when_read_only(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        called: list[str] = []
        import src.storage.db_backend as db_backend

        monkeypatch.setattr(db_backend, "is_pg_enabled", lambda: True)
        monkeypatch.setattr(db_backend, "ensure_pg_schema", lambda: called.append("ddl"))

        monkeypatch.setenv("READ_ONLY", "1")
        RunHistoryRepository(db_path=tmp_path / "dummy.db")
        assert called == []

        monkeypatch.setenv("READ_ONLY", "0")
        RunHistoryRepository(db_path=tmp_path / "dummy.db")
        assert called == ["ddl"]


class TestEnsureRoRoleScript:
    def test_script_is_executable_and_uses_explicit_table_allowlist(self) -> None:
        assert ENSURE_RO_SCRIPT.is_file()
        assert bool(ENSURE_RO_SCRIPT.stat().st_mode & stat.S_IXUSR)
        body = ENSURE_RO_SCRIPT.read_text(encoding="utf-8")
        sql_lines = "\n".join(
            line for line in body.splitlines() if not line.lstrip().startswith("#")
        )
        # 全表 SELECT / ALTER DEFAULT PRIVILEGES を絶対に付与しない
        assert "GRANT SELECT ON ALL TABLES" not in sql_lines
        assert "ALTER DEFAULT PRIVILEGES" not in sql_lines
        # access_audit は append-only (INSERT 可、UPDATE/DELETE/TRUNCATE 拒否)
        assert "GRANT INSERT ON TABLE public.access_audit" in body
        assert "REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.access_audit" in body
        assert "access_audit_id_seq" in body
        # restore_db.sh に組み込まれている
        restore_body = RESTORE_DB_SCRIPT.read_text(encoding="utf-8")
        assert "ensure_ro_role.sh" in restore_body
        assert "CONTAINERS_STOPPED" in restore_body

    def test_script_executes_sql_with_fake_docker(self, tmp_path: Path) -> None:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        captured_sql = tmp_path / "captured.sql"
        fake_docker = bin_dir / "docker"
        fake_docker.write_text(
            f"#!/bin/sh\ncat > '{captured_sql}'\nexit 0\n",
            encoding="utf-8",
        )
        fake_docker.chmod(0o755)

        res = subprocess.run(
            ["/bin/bash", str(ENSURE_RO_SCRIPT)],
            env={
                **os.environ,
                "KUEBIKO_REPO": str(tmp_path),
                "KUEBIKO_DOCKER_BIN": str(fake_docker),
                "POSTGRES_RO_PASSWORD": "test-ro-secret-value",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr
        sql = captured_sql.read_text(encoding="utf-8")
        assert "kuebiko_ro" in sql
        assert "allow_tables" in sql
        assert "access_audit_id_seq" in sql

    def test_script_fails_without_password(self, tmp_path: Path) -> None:
        env: dict[str, Any] = {k: v for k, v in os.environ.items() if k != "POSTGRES_RO_PASSWORD"}
        env["KUEBIKO_REPO"] = str(tmp_path)
        res = subprocess.run(
            ["/bin/bash", str(ENSURE_RO_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 2
